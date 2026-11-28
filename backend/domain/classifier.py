"""Group-separated calibration and deterministic forest scoring."""
from collections import defaultdict
import hashlib
import json

from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import balanced_accuracy_score
from sklearn.model_selection import GroupKFold

from core.errors import DomainError
from domain.contracts import CupClass
from domain.features import FEATURE_NAMES, RoastFeatures, from_record

MIN_SAMPLE_DAYS = 3
MIN_VALIDATION = 0.70
MIN_RELEASE_CONFIDENCE = 0.65
RANDOM_SEED = 89


def model():
    return RandomForestClassifier(
        n_estimators=72,
        max_depth=5,
        min_samples_leaf=2,
        class_weight="balanced",
        random_state=RANDOM_SEED,
        n_jobs=1,
    )


def train_and_grade(archive: list[dict], trace: RoastFeatures):
    daily_labels = defaultdict(set)
    for row in archive:
        daily_labels[row["roast_day"]].add(row["cup_class"])
    required = {classification.value for classification in CupClass}
    complete_days = {day for day, labels in daily_labels.items() if labels == required}
    usable = [row for row in archive if row["roast_day"] in complete_days]
    if len(complete_days) < MIN_SAMPLE_DAYS or len(usable) < MIN_SAMPLE_DAYS * 6:
        raise DomainError(409, "Need three prior roast days with all three cup classes and at least 18 references")

    vectors = [from_record(row).row() for row in usable]
    labels = [row["cup_class"] for row in usable]
    groups = [row["roast_day"].isoformat() for row in usable]
    cv = GroupKFold(n_splits=MIN_SAMPLE_DAYS)
    folds = []
    for train, test in cv.split(vectors, labels, groups):
        fitted = model().fit([vectors[i] for i in train], [labels[i] for i in train])
        predictions = fitted.predict([vectors[i] for i in test])
        folds.append({
            "test_days": sorted({groups[i] for i in test}),
            "balanced_accuracy": round(float(balanced_accuracy_score([labels[i] for i in test], predictions)), 5),
        })

    quality = sum(fold["balanced_accuracy"] for fold in folds) / len(folds)
    fitted = model().fit(vectors, labels)
    probabilities = {str(label): round(float(weight), 5)
                     for label, weight in zip(fitted.classes_, fitted.predict_proba([trace.row()])[0])}
    predicted = max(probabilities, key=probabilities.get)
    fingerprint = hashlib.sha256(json.dumps(
        [(row["reference_code"], day, values, label)
         for row, day, values, label in zip(usable, groups, vectors, labels)],
        separators=(",", ":"),
    ).encode()).hexdigest()
    return {
        "predicted_class": predicted,
        "confidence": probabilities[predicted],
        "balanced_accuracy": round(quality, 5),
        "evidence": {
            "model": "balanced random forest",
            "random_seed": RANDOM_SEED,
            "reference_count": len(usable),
            "roast_days": sorted(day.isoformat() for day in complete_days),
            "reference_sha256": fingerprint,
            "validation": folds,
            "probabilities": probabilities,
            "feature_values": trace.describe(),
            "feature_importance": {key: round(float(value), 5)
                                   for key, value in zip(FEATURE_NAMES, fitted.feature_importances_)},
            "meets_validation_threshold": quality >= MIN_VALIDATION,
        },
    }
