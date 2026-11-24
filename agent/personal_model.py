"""Local, check-in-supervised load learning with chronological validation.

Artifacts are JSON settings in this user's database, never shared model files.
Condition predictions and alert feedback are not training labels.
"""
from __future__ import annotations

import math

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import balanced_accuracy_score, brier_score_loss
from sklearn.preprocessing import StandardScaler

MODEL_KEY = 'load_personal_model_v1'
STATUS_KEY = 'load_personal_training_status'
SINCE_KEY = 'load_personal_training_since'


def predict_personal(artifact: dict, vectors, feature_names: list[str]) -> np.ndarray:
    """Apply the serialised scaler and logistic regression to feature vectors."""
    if artifact['version'] != 1 or artifact['feature_names'] != feature_names:
        raise ValueError('Personal model feature specification changed')
    x = np.asarray(vectors, dtype=float)
    mean, scale, coef = [np.asarray(artifact[k], dtype=float) for k in ('mean', 'scale', 'coef')]
    if x.ndim != 2 or x.shape[1] != len(feature_names) + 1:
        raise ValueError('Invalid personal feature shape')
    if any(v.shape != (x.shape[1],) for v in (mean, scale, coef)) or not (scale > 0).all():
        raise ValueError('Invalid personal model coefficients')
    if not all(np.isfinite(v).all() for v in (x, mean, scale, coef)) or not math.isfinite(artifact['intercept']):
        raise ValueError('Nonfinite personal model input')
    logits = np.clip(((x - mean) / scale) @ coef + artifact['intercept'], -40, 40)
    return 1 / (1 + np.exp(-logits))


def train_candidate(events: list[dict], feature_names: list[str], config, previous: dict | None,
                    previous_status: dict, fallback) -> tuple[dict | None, dict]:
    """Fit only on earlier events; evaluate on fresh, nonoverlapping later windows.

    Candidate stays fitted on the training portion: validation never enters that fit.
    On the next attempt previous validation events may become training events, but
    the next validation set must be newer than the last evaluated timestamp.
    """
    minimum = config.get('checkins.min_ratings_for_personal_model')
    status = dict(state='waiting_for_labels', matched_checkins=len(events), required_checkins=minimum)
    if len(events) < minimum:
        return None, status
    split = int(len(events) * (1 - config.get('load.personal_validation_fraction')))
    if split < 2 or split >= len(events):
        return None, dict(status, state='insufficient_training_data')
    train = events[:split]
    boundary = max(train[-1]['ts'], previous_status.get('evaluated_until', 0),
                   (previous or {}).get('validation', {}).get('evaluated_until', 0))
    validation = [e for e in events[split:] if e['window_start'] > boundary]
    if len(validation) < config.get('load.personal_min_validation_checkins'):
        return None, dict(status, state='waiting_for_fresh_validation')
    threshold = previous['rating_threshold'] if previous else float(np.median([e['rating'] for e in train]))
    y_train = np.array([int(e['rating'] > threshold) for e in train])
    y_valid = np.array([int(e['rating'] > threshold) for e in validation])
    if min(np.bincount(y_train, minlength=2)) < 2 or min(np.bincount(y_valid, minlength=2)) < 2:
        return None, dict(status, state='waiting_for_both_classes')
    x_train = np.array([e['vector'] for e in train])
    x_valid = np.array([e['vector'] for e in validation])
    scaler = StandardScaler().fit(x_train)
    model = LogisticRegression(C=config.get('load.personal_regularization_c'), max_iter=1000,
                               random_state=0).fit(scaler.transform(x_train), y_train)
    candidate = dict(version=1, feature_names=feature_names, mean=scaler.mean_.tolist(),
                     scale=scaler.scale_.tolist(), coef=model.coef_[0].tolist(),
                     intercept=float(model.intercept_[0]), rating_threshold=threshold,
                     train_until=train[-1]['ts'], trained_checkins=len(train))
    predicted = predict_personal(candidate, x_valid, feature_names)
    # Re-evaluate the incumbent on the same fresh validation labels.
    incumbent = predict_personal(previous, x_valid, feature_names) if previous else fallback(x_valid[:, -1])
    baseline = np.full(len(validation), float(y_train.mean()))
    def measure(probability):
        return dict(balanced_accuracy=float(balanced_accuracy_score(y_valid, probability >= .5)),
                    brier_loss=float(brier_score_loss(y_valid, probability)))
    cand, current, majority = [measure(p) for p in (predicted, incumbent, baseline)]
    improvement = config.get('load.personal_min_improvement')
    promoted = all(cand['balanced_accuracy'] >= reference['balanced_accuracy'] + improvement
                   and cand['brier_loss'] < reference['brier_loss'] for reference in (current, majority))
    status.update(state='promoted' if promoted else 'candidate_rejected',
                  trained_checkins=len(train), validation_checkins=len(validation),
                  evaluated_until=validation[-1]['ts'], rating_threshold=threshold,
                  candidate=cand, incumbent=current, majority_baseline=majority)
    return (candidate if promoted else None), status
