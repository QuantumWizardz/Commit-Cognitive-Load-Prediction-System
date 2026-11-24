"""Personal learning: real feedback only, future validation, and persistent scoring."""
import numpy as np
import pandas as pd
import pytest

from agent.calibration import Calibration
from agent.load_scorer import LoadScorer
from agent.personal_model import MODEL_KEY, STATUS_KEY, SINCE_KEY, predict_personal, train_candidate


def events(count=20, signal=True):
    return [dict(ts=1_700_000_000+i*3600, window_start=1_700_000_000+i*3600-900,
                 rating=5 if i % 2 else 1, vector=[float(4 if i % 2 else -4) if signal else 0., .5])
            for i in range(count)]


def test_promotes_only_with_future_improvement_and_training_only_threshold(config):
    data = events()
    candidate, status = train_candidate(data, ['x'], config, None, {}, lambda p:p)
    assert candidate is not None
    assert status['candidate']['balanced_accuracy'] == 1
    assert status['incumbent']['balanced_accuracy'] == .5
    assert candidate['train_until'] < data[14]['window_start']
    # Changing validation ratings cannot affect the fitted median or coefficients.
    altered = [dict(e) for e in data]
    for e in altered[14:]:
        e['rating'] = 4 if e['rating'] == 5 else 2
    second, _ = train_candidate(altered, ['x'], config, None, {}, lambda p:p)
    assert second['rating_threshold'] == candidate['rating_threshold']
    assert second['coef'] == candidate['coef']
    again, again_status = train_candidate(data, ['x'], config, candidate, status, lambda p:p)
    assert again is None
    assert again_status['state'] == 'waiting_for_fresh_validation'


def test_rejects_unhelpful_and_one_class_candidates(config):
    candidate, status = train_candidate(events(signal=False), ['x'], config, None, {}, lambda p:p)
    assert candidate is None and status['state'] == 'candidate_rejected'
    data = events()
    for row in data:
        row['rating'] = 3
    candidate, status = train_candidate(data, ['x'], config, None, {}, lambda p:p)
    assert candidate is None and status['state'] == 'waiting_for_both_classes'


def test_overlapping_label_windows_cannot_enter_validation(config):
    data = events()
    for e in data[14:]:
        e['window_start'] = data[13]['ts'] - 60
    candidate, status = train_candidate(data, ['x'], config, None, {}, lambda p:p)
    assert candidate is None and status['state'] == 'waiting_for_fresh_validation'


class GenericModel:
    classes_ = np.array(['low', 'high'])

    def predict_proba(self, frame):
        return np.full((len(frame), 2), .5)


def scorer_with_data(storage, config, monkeypatch, count=20):
    monkeypatch.setattr('agent.load_scorer.joblib.load', lambda _: GenericModel())
    data = events(count)
    for e in data:
        storage.save_minute(dict(ts=e['ts']-60, mode='active', features={'x':e['vector'][0]},
                                 condition='neutral', load_score=50))
        storage.add_checkin(e['ts'], e['rating'])
    return LoadScorer('unused', ['x'], storage, config), data[-1]['ts']+60


def test_training_persists_and_is_used_after_restart(storage, config, monkeypatch):
    scorer, now = scorer_with_data(storage, config, monkeypatch)
    scorer.maybe_refit(now)
    artifact = storage.get_setting(MODEL_KEY)
    assert artifact is not None
    assert storage.get_setting(STATUS_KEY)['state'] == 'promoted'
    assert not scorer.needs_refit(now + 2*86400)  # no new feedback, no retraining
    restarted = LoadScorer('unused', ['x'], storage, config)
    assert restarted.score(pd.DataFrame({'x':[4.]}), 'neutral') > 50
    assert restarted.score(pd.DataFrame({'x':[-4.]}), 'neutral') < 50
    config.set('load.personal_learning_enabled', False)
    assert restarted.score(pd.DataFrame({'x':[4.]}), 'neutral') == 50
    assert not restarted.needs_refit(now+86400)


def test_six_checkins_wait_instead_of_overfitting(storage, config, monkeypatch):
    scorer, now = scorer_with_data(storage, config, monkeypatch, 6)
    scorer.maybe_refit(now)
    assert storage.get_setting(MODEL_KEY) is None
    assert storage.get_setting(STATUS_KEY)['state'] == 'waiting_for_labels'


def test_invalid_features_and_future_checkins_are_excluded(storage, config, monkeypatch):
    scorer, now = scorer_with_data(storage, config, monkeypatch, 6)
    storage.save_minute(dict(ts=now-1, mode='active', features={'x':float('nan')}))
    storage.add_checkin(now+3600, 5)
    rows = scorer.training_events(now)
    assert len(rows) == 6
    assert all(np.isfinite(e['vector']).all() for e in rows)


def test_recalibration_clears_learning_and_excludes_old_feature_scale(storage, config, monkeypatch):
    scorer, now = scorer_with_data(storage, config, monkeypatch)
    scorer.maybe_refit(now)
    assert storage.get_setting(MODEL_KEY)
    monkeypatch.setattr('agent.calibration.time.time', lambda: now+1)
    Calibration(storage, 15, ['x']).restart()
    assert storage.get_setting(MODEL_KEY) is None
    assert storage.get_setting(STATUS_KEY) is None
    assert storage.get_setting(SINCE_KEY) == now+1
    assert scorer.training_events(now+2) == []


def test_feature_mismatch_falls_back_without_stopping_predictions(storage, config, monkeypatch):
    scorer, now = scorer_with_data(storage, config, monkeypatch)
    scorer.maybe_refit(now)
    artifact = storage.get_setting(MODEL_KEY)
    artifact['feature_names'] = ['different']
    storage.set_setting(MODEL_KEY, artifact)
    assert scorer.score(pd.DataFrame({'x':[4.]}), 'neutral') == 50
    with pytest.raises(ValueError):
        predict_personal(artifact, [[4,.5]], ['x'])


def test_rejects_regression_against_an_already_good_predictor(config):
    data = events()
    # Make the fallback perfectly predictive; no candidate can improve on it.
    for e in data:
        e['vector'][-1] = .9 if e['rating'] == 5 else .1
    candidate, status = train_candidate(data, ['x'], config, None, {}, lambda p:p)
    assert candidate is None
    assert status['state'] == 'candidate_rejected'
    assert status['incumbent']['balanced_accuracy'] == 1
