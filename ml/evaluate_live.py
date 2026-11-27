"""Read-only evaluation of locally collected data, separate from demo artifacts."""
import argparse
import csv
import json
import os
import re
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

os.environ.setdefault('MPLCONFIGDIR', '/tmp/commit-live-matplotlib')
import joblib
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.metrics import accuracy_score, balanced_accuracy_score, confusion_matrix, f1_score, precision_score, recall_score

ROOT = Path(__file__).resolve().parents[1]
TZ = ZoneInfo('Asia/Kolkata')


def save_csv(path, rows):
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]) if rows else
                                ['timestamp', 'rating', 'active_minutes', 'true_high', 'predicted_high', 'high_probability'])
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, default=Path.home() / 'Library/Application Support/Commit/commit.db')
    parser.add_argument('--end-date', default=datetime.now(TZ).date().isoformat())
    parser.add_argument('--user-id', required=True, help='Anonymous identifier; letters, numbers, hyphens and underscores only')
    args = parser.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}', args.user_id):
        parser.error('--user-id must be a safe anonymous identifier (1–64 characters)')
    if not args.database.is_file():
        parser.error('Collector database does not exist; supply --database with its path')
    end = datetime.fromisoformat(args.end_date).replace(tzinfo=TZ) + timedelta(days=1)
    begin = end - timedelta(days=3)
    user_folder = ROOT / 'ml/reports/live' / args.user_id
    user_folder.mkdir(parents=True, exist_ok=True)
    # Each evaluation gets a new folder; previous reports are never overwritten.
    import tempfile
    out = Path(tempfile.mkdtemp(prefix=args.end_date + '_', dir=user_folder))
    # mode=ro never creates or modifies the collector database.
    connection = sqlite3.connect(args.database.resolve().as_uri() + '?mode=ro', uri=True)
    connection.execute('BEGIN')
    bounds = (int(begin.timestamp()), int(end.timestamp()))
    minutes = connection.execute('SELECT ts,mode,features_json,condition,load_score FROM minutes WHERE ts>=? AND ts<? ORDER BY ts', bounds).fetchall()
    preceding = connection.execute('SELECT ts,mode,features_json,condition,load_score FROM minutes WHERE ts>=? AND ts<? ORDER BY ts', (bounds[0]-900,bounds[0])).fetchall()
    checkins = connection.execute('SELECT ts,rating FROM checkins WHERE ts>=? AND ts<? ORDER BY ts', bounds).fetchall()
    alerts = connection.execute('SELECT feedback FROM alerts WHERE ts>=? AND ts<?', bounds).fetchall()
    connection.close()
    features = json.loads((ROOT / 'shared/models/features.json').read_text())['feature_names']
    model = joblib.load(ROOT / 'shared/models/load_model.pkl')
    high_column = list(model.classes_).index('high')
    # Same relative-load definition as notebook 04, exploratory: above own median.
    invalid_checkins = sum(not isinstance(rating, int) or not 1 <= rating <= 5 for _,rating in checkins)
    valid_checkins = [(ts,rating) for ts,rating in checkins if isinstance(rating,int) and 1 <= rating <= 5]
    median = float(np.median([rating for _, rating in valid_checkins])) if valid_checkins else None
    valid_minutes = []
    invalid_features = 0
    for row in preceding + minutes:
        if row[1] != 'active':
            continue
        try:
            values = json.loads(row[2])
            vector = np.array([values[name] for name in features], dtype=float)
            if not np.isfinite(vector).all():
                raise ValueError('Nonfinite feature')
            valid_minutes.append((row[0], dict(zip(features, vector))))
        except (TypeError, ValueError, KeyError):
            invalid_features += 1
    paired = []
    for ts, rating in valid_checkins:
        window = [r for r in valid_minutes if ts - 15 * 60 <= r[0] < ts]
        if not window:
            continue
        # Stored features are already normalised by the live agent. Do not normalise twice.
        frame = pd.DataFrame([r[1] for r in window])[features]
        probability = float(model.predict_proba(frame)[:, high_column].mean())
        paired.append(dict(timestamp=datetime.fromtimestamp(ts, TZ).isoformat(), rating=rating,
                           active_minutes=len(window), true_high=int(rating > median),
                           predicted_high=int(probability >= .5), high_probability=probability))
    summary = dict(data_status='measured_live_exploratory', user_id=args.user_id, begin=begin.isoformat(), end_exclusive=end.isoformat(),
                   logged_minutes=len(minutes), active_minutes=sum(r[1]=='active' for r in minutes),
                   checkins=len(checkins), matched_checkins=len(paired),
                   unmatched_checkins=len(checkins)-len(paired), rating_median=median,
                   invalid_checkins=invalid_checkins, invalid_or_missing_active_features=invalid_features,
                   accuracy=None, macro_f1=None, macro_precision=None, macro_recall=None,
                   balanced_accuracy=None, majority_baseline_accuracy=None,
                   condition_accuracy=None, combined_retrained_accuracy=None)
    rated = [r[0] for r in alerts if r[0] in ('up', 'down')]
    summary.update(alerts=len(alerts), rated_alerts=len(rated), positive_alert_ratings=rated.count('up'),
                   alert_positive_feedback_rate=rated.count('up')/len(rated) if rated else None)
    lines = ['# Live collected data — measured evaluation', '',
             f'Collection window: {begin.date()} through {(end-timedelta(days=1)).date()} (Asia/Kolkata).', '',
             f'{len(minutes)} logged minutes; {summary["active_minutes"]} active minutes; {len(checkins)} check-ins; {len(paired)} matched check-ins.', '',
             f'Anonymous user: {args.user_id}. Unmatched check-ins: {len(checkins)-len(paired)}; invalid ratings: {invalid_checkins}; active feature rows missing or invalid (including 15-minute boundary context): {invalid_features}.', '',
             '## Load predictions versus user check-ins', '',
             'One sample per check-in, using the mean generic load-model probability over active minutes in the preceding 15 minutes (matching app configuration). Stored normalised features are passed directly to the exported model. High load means rating above the median of all check-ins in this window; prediction is high at probability ≥ 0.5. This retrospective threshold defines relative load; it is not a fitted personal model. No model was retrained on these labels. Current exported-model predictions are recomputed, not historical boosted dashboard load scores.', '']
    if paired:
        truth = [r['true_high'] for r in paired]
        predicted = [r['predicted_high'] for r in paired]
        values = dict(accuracy=accuracy_score(truth, predicted),
                      macro_f1=f1_score(truth, predicted, labels=[0,1], average='macro', zero_division=0),
                      macro_precision=precision_score(truth, predicted, labels=[0,1], average='macro', zero_division=0),
                      macro_recall=recall_score(truth, predicted, labels=[0,1], average='macro', zero_division=0),
                      balanced_accuracy=balanced_accuracy_score(truth, predicted) if len(set(truth))==2 else None,
                      majority_baseline_accuracy=max(truth.count(0),truth.count(1))/len(truth))
        summary.update(values)
        cm = confusion_matrix(truth, predicted, labels=[0,1])
        summary['confusion_matrix'] = cm.tolist()
        if len(set(truth)) < 2:
            lines += ['Only one actual class is present. Balanced accuracy is unavailable; macro metrics average both predefined classes with undefined values set to zero, so they do not establish discrimination between low and high load.', '']
        lines += ['| Metric | Measured value |', '|---|---:|']
        lines += [f'| {name} | {value:.2%} |' if value is not None else f'| {name} | Not available: only one true class |' for name,value in values.items()]
        lines += ['', 'Confusion matrix (rows actual, columns predicted; low, high):', '',
                  f'```text\n{cm}\n```', '',
                  '**Very small personal sample:** descriptive agreement only; not evidence of generalisation or an improvement over SWELL. Some windows may have few active minutes. The label median uses this evaluation window and is not a training-only deployment threshold.', '']
        fig, ax = plt.subplots(figsize=(6,5))
        ax.imshow(cm, cmap='Blues', vmin=0)
        for i in range(2):
            for j in range(2):
                ax.text(j,i,str(cm[i,j]),ha='center',va='center')
        ax.set(xticks=[0,1], yticks=[0,1], xticklabels=['low','high'], yticklabels=['low','high'], xlabel='Predicted load', ylabel='Check-in relative load', title=f'Live load evaluation: {len(paired)} check-ins')
        fig.text(.5,.02,'Exploratory personal sample; not a generalisation benchmark',ha='center',fontsize=8)
        fig.tight_layout(rect=(0,.05,1,1)); fig.savefig(out/'load_confusion.png',dpi=160); plt.close(fig)
    else:
        lines += ['No check-ins could be matched to active feature rows; accuracy is unavailable.', '']
        summary['confusion_matrix'] = [[0,0],[0,0]]
        fig, ax = plt.subplots(figsize=(6,5))
        ax.text(.5,.5,'No matched check-ins\nMetrics unavailable',ha='center',va='center')
        ax.set_axis_off()
        fig.savefig(out/'load_confusion.png',dpi=160); plt.close(fig)
    lines += ['## Alert feedback', '', f'{rated.count("up")} positive out of {len(rated)} rated alerts ({len(alerts)} total alerts). This measures perceived alert usefulness, not classification accuracy.', '',
              '## Existing SWELL results and combined data', '',
              'The original SWELL CSVs in the parent reports folder remain unchanged. Their test population and labels differ from this personal live evaluation, so their metrics are not averaged with the live metrics. There are no user-supplied true condition labels in the collector database: `minutes.condition` is a model prediction. Condition accuracy and SWELL-plus-live supervised retraining are therefore unavailable. Do not train or evaluate using those predictions as ground truth.', '',
              'Demo folders are excluded entirely. The source database is read only; exported outputs omit app names, domains, and raw feature vectors.', '',
              'Regenerate from the repository root with `venv/bin/python ml/evaluate_live.py --user-id '+args.user_id+' --database "/path/to/collector.db" --end-date '+args.end_date+'`.', '']
    save_csv(out/'load_checkin_predictions.csv', paired)
    (out/'summary.json').write_text(json.dumps(summary, indent=2, allow_nan=False)+'\n')
    (out/'REPORT.md').write_text('\n'.join(lines))
    exported = list(csv.DictReader((out/'load_checkin_predictions.csv').open()))
    assert len(exported) == summary['matched_checkins']
    assert sum(map(sum, summary['confusion_matrix'])) == len(exported)
    if exported:
        assert sum(r['true_high'] == r['predicted_high'] for r in exported)/len(exported) == summary['accuracy']
    print('Report folder:', out)
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
