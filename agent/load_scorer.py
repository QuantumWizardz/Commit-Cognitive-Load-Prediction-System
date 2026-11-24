"""
agent/load_scorer.py — the 0–100 cognitive load score (README module M1.6).

Every active minute:
  1. base score = load_model.pkl probability of "high" load (0–1);
  2. a validated personal model learns activity features plus the generic probability;
     otherwise use the existing calibration or generic score;
  3. add a small configurable boost (load.condition_boost) under Interruptions or Time pressure;
  4. clip to 0–100.

Personal training uses at least 20 matched check-ins, earlier windows for fitting and
fresh later windows for validation. Promotion requires better balanced accuracy and
Brier loss than both the incumbent and a training-prevalence baseline. Failed
candidates leave the current model intact. Attempts are throttled by load.refit_days.

Why: in Phase 0 the generic load model was close to chance on new people, so personal
calibration from the user's own ratings is what makes this score meaningful.
"""

from __future__ import annotations

import logging
import math
import statistics
import time
import hashlib
import json

import joblib
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from agent.personal_model import MODEL_KEY, STATUS_KEY, SINCE_KEY, predict_personal, train_candidate

log = logging.getLogger(__name__)

CALIBRATION_KEY = "load_personal_calibration"
HIGH_LOAD_CLASS = "high"
PRESSURE_CONDITIONS = ("interruptions", "time_pressure")
SECONDS_PER_DAY = 24 * 60 * 60
SECONDS_PER_MINUTE = 60
MAX_SCORE = 100.0


def fit_personal_calibration(pairs: list[tuple[float, int]]) -> dict | None:
    """
    Fit the mapping from model probability to the user's own ratings.

    In:  list of (model probability of high load, user's 1–5 rating), one per check-in.
    Out: {"coef", "intercept"} of a logistic regression, or None if the ratings are all
         on one side of the median (nothing to learn yet).
    """
    probabilities = np.array([[p] for p, _ in pairs])
    ratings = [rating for _, rating in pairs]
    median_rating = statistics.median(ratings)
    labels = np.array([1 if rating > median_rating else 0 for rating in ratings])
    if labels.min() == labels.max():
        return None
    model = LogisticRegression().fit(probabilities, labels)
    return {"coef": float(model.coef_[0][0]), "intercept": float(model.intercept_[0])}


def apply_personal_calibration(probability: float, calibration: dict) -> float:
    """
    Map a model probability to a personal 0–100 score.

    In:  probability of high load, the fitted {"coef", "intercept"}.
    Out: 100 × sigmoid(coef × probability + intercept).
    """
    logit = calibration["coef"] * probability + calibration["intercept"]
    return MAX_SCORE / (1.0 + math.exp(-logit))


class LoadScorer:
    """Computes the load score and keeps the personal calibration up to date."""

    def __init__(self, model_path, feature_names: list[str], storage, config):
        """
        In:  path to load_model.pkl, the model's feature names, storage, config.
        """
        self.model = joblib.load(model_path)
        self.high_column = [str(c) for c in self.model.classes_].index(HIGH_LOAD_CLASS)
        self.feature_names = feature_names
        self.storage = storage
        self.config = config

    def high_probability(self, model_input: pd.DataFrame) -> list[float]:
        """Model probability of high load for each row of a normalised feature table."""
        return [float(p) for p in self.model.predict_proba(model_input)[:, self.high_column]]

    def score(self, model_input: pd.DataFrame, smoothed_condition: str) -> float:
        """
        The 0–100 load score of one minute.

        In:  one-row normalised feature table, the smoothed condition.
        Out: the load score (rounded to 1 decimal).
        """
        probability = self.high_probability(model_input)[0]
        score = self.fallback_probability(np.array([probability]))[0] * MAX_SCORE
        personal = self.storage.get_setting(MODEL_KEY)
        if personal is not None and self.config.get('load.personal_learning_enabled'):
            try:
                vector = np.column_stack((model_input[self.feature_names].to_numpy(), [probability]))
                score = float(predict_personal(personal, vector, self.feature_names)[0]) * MAX_SCORE
            except (KeyError, TypeError, ValueError):
                log.exception('Invalid personal model; using generic/legacy score')
        if smoothed_condition in PRESSURE_CONDITIONS:
            score += self.config.get("load.condition_boost")
        return round(min(max(score, 0.0), MAX_SCORE), 1)

    # ------------------------------------------------------------ personal calibration

    def fallback_probability(self, probabilities) -> np.ndarray:
        """The pre-existing generic/legacy calibration used for promotion comparison."""
        calibration = self.storage.get_setting(CALIBRATION_KEY)
        if calibration is None:
            return np.asarray(probabilities)
        return np.array([apply_personal_calibration(float(p), calibration) / MAX_SCORE for p in probabilities])

    def training_events(self, now: float) -> list[dict]:
        """One labelled feature-window per real check-in, never one label per minute."""
        since = max(self.storage.get_setting(SINCE_KEY, 0),
                    now - self.config.get('data.retention_days') * SECONDS_PER_DAY)
        window = self.config.get('load.checkin_window_minutes') * SECONDS_PER_MINUTE
        events = []
        for ts, rating in self.storage.all_checkins():
            if ts < since or ts > now or not isinstance(rating, int) or not 1 <= rating <= 5:
                continue
            minutes = self.storage.active_minutes_between(max(since, ts - window), ts)
            valid = []
            for minute in minutes:
                try:
                    vector = np.array([minute['features'][name] for name in self.feature_names], dtype=float)
                    if np.isfinite(vector).all():
                        valid.append(vector)
                except (KeyError, TypeError, ValueError):
                    continue
            if not valid:
                continue
            frame = pd.DataFrame(valid, columns=self.feature_names)
            vector = np.r_[frame.mean().to_numpy(), np.mean(self.high_probability(frame))]
            events.append(dict(ts=ts, window_start=max(since, ts-window), rating=rating, vector=vector.tolist()))
        return events

    def checkin_pairs(self) -> list[tuple[float, int]]:
        """
        Pair each check-in rating with the model's average probability in the active minutes
        just before it (load.checkin_window_minutes).

        Out: list of (probability, rating). Check-ins with no active minutes before them are skipped.
        """
        window_seconds = self.config.get("load.checkin_window_minutes") * SECONDS_PER_MINUTE
        pairs = []
        for checkin_ts, rating in self.storage.all_checkins():
            minutes = self.storage.active_minutes_between(checkin_ts - window_seconds, checkin_ts)
            if not minutes:
                continue
            model_input = pd.DataFrame([m["features"] for m in minutes])[self.feature_names]
            pairs.append((float(np.mean(self.high_probability(model_input))), rating))
        return pairs

    def needs_refit(self, now: float) -> bool:
        """Retry on new real feedback, with a configurable interval between fits."""
        if not self.config.get('load.personal_learning_enabled'):
            return False
        checkins = [(ts,rating) for ts,rating in self.storage.all_checkins() if ts <= now]
        if not checkins:
            return False
        fingerprint = hashlib.sha256(json.dumps(checkins).encode()).hexdigest()
        status = self.storage.get_setting(STATUS_KEY, {})
        if fingerprint == status.get('checkin_fingerprint'):
            return False
        return now - status.get('attempted_at', 0) >= self.config.get('load.refit_days') * SECONDS_PER_DAY

    def maybe_refit(self, now: float | None = None) -> None:
        """Train and validate personal candidates; rejected candidates never replace scoring."""
        now = time.time() if now is None else now
        try:
            if not self.needs_refit(now):
                return
            checkins = [(ts,rating) for ts,rating in self.storage.all_checkins() if ts <= now]
            previous_status = self.storage.get_setting(STATUS_KEY, {})
            personal = self.storage.get_setting(MODEL_KEY)
            if personal and personal.get('feature_names') != self.feature_names:
                personal = None
            candidate, status = train_candidate(self.training_events(now), self.feature_names,
                                                self.config, personal, previous_status, self.fallback_probability)
            status.update(attempted_at=now, checkin_fingerprint=hashlib.sha256(json.dumps(checkins).encode()).hexdigest())
            # Preserve the fresh-validation watermark even while waiting for more labels.
            status.setdefault('evaluated_until', previous_status.get('evaluated_until', 0))
            if candidate is not None:
                candidate.update(fitted_at=now, validation=status)
                self.storage.set_setting(MODEL_KEY, candidate)
            self.storage.set_setting(STATUS_KEY, status)
            log.info('Personal load learning: %s (%d matched check-ins)', status['state'], status['matched_checkins'])
        except Exception:
            log.exception("Personal load calibration failed; keeping the previous one.")
