"""Fit an interpretable color-transition model from calibration coupons."""
from hashlib import sha256
import json

from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from core.errors import DomainError
from domain.grade_policy import MIN_TRAINING_COUNT

FEATURES = ("previous_color", "target_color", "purge_seconds", "specks", "color_delta", "residue_mg")


def vector(row):
    return [row[key] for key in FEATURES]


def corpus_digest(history) -> str:
    """Stable SHA-256 over exactly the rows used to train one decision."""
    payload = [
        {key: row[key] for key in (*FEATURES, "sample_id", "contaminated")}
        for row in history
    ]
    return sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def score(history, coupon):
    labels = [row["contaminated"] for row in history]
    if len(history) < MIN_TRAINING_COUNT or len(set(labels)) < 2:
        raise DomainError(409, "Insufficient labelled calibration coupons")
    categories = [{row[key] for row in history} for key in FEATURES[:2]]
    if any(coupon[key] not in values for key, values in zip(FEATURES[:2], categories, strict=True)):
        raise DomainError(409, "Color outside the calibration corpus")
    transform = ColumnTransformer([
        ("color_pairs", OneHotEncoder(handle_unknown="error"), [0, 1]),
        ("measurements", StandardScaler(), [2, 3, 4, 5]),
    ])
    model = make_pipeline(transform, LogisticRegression(C=1.0, max_iter=250, random_state=19))
    model.fit([vector(row) for row in history], labels)
    probability = float(model.predict_proba([vector(coupon)])[0][1])
    return probability, corpus_digest(history)
