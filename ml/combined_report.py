"""Present measured SWELL and live evaluations together without pooling unlike tests."""
import argparse
import csv
import json
import os
from pathlib import Path
import shutil
import tempfile

os.environ.setdefault('MPLCONFIGDIR', '/tmp/commit-live-matplotlib')
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

REPORTS = Path(__file__).resolve().parent / 'reports'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live-report', type=Path, required=True)
    args = parser.parse_args()
    live = json.loads((args.live_report/'summary.json').read_text())
    if live['data_status'] != 'measured_live_exploratory':
        raise ValueError('Only measured live reports are accepted')
    rows = []
    for file, target, model, task in [
        ('condition_results.csv','condition','random_forest','Condition (3 classes)'),
        ('load_results.csv','load_person_median','logistic_regression','Load (low/high)'),
        ('stressed_results.csv','stressed','random_forest','Stress (binary)')]:
        measured = list(csv.DictReader((REPORTS/file).open()))
        entry = next(r for r in measured if r['target']==target and r['model']==model and r['scheme']=='loso')
        baseline = next(r for r in measured if r['target']==target and r['model']=='majority' and r['scheme']=='loso')
        rows.append(dict(source='SWELL',task=task,model=model,evaluation='LOSO: 25 participants, fold means',
                         accuracy=float(entry['accuracy_mean']), macro_f1=float(entry['macro_f1_mean']),
                         balanced_accuracy=float(entry['balanced_accuracy_mean']),
                         majority_baseline_accuracy=float(baseline['accuracy_mean'])))
    rows.append(dict(source='Live',task='Load (low/high)',model='SWELL exported load model',
                     evaluation=f"Exploratory: {live['matched_checkins']} check-ins",
                     **{key:live.get(key) for key in ['accuracy','macro_f1','balanced_accuracy','majority_baseline_accuracy']}))
    destination = REPORTS/'combined'
    destination.mkdir(exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix='measured_',dir=destination))
    with (out/'metrics.csv').open('w',newline='') as stream:
        writer = csv.DictWriter(stream,fieldnames=list(rows[0]))
        writer.writeheader(); writer.writerows(rows)
    metadata = dict(evaluations=rows,live_source=str(args.live_report.resolve()),
                    pooled_accuracy=None,combined_retrained_accuracy=None,
                    reason='Different sampling units, targets and evaluation protocols; no combined supervised model was trained.')
    (out/'summary.json').write_text(json.dumps(metadata,indent=2)+'\n')
    metrics = ['accuracy','macro_f1','balanced_accuracy','majority_baseline_accuracy']
    matrix = np.array([[r[m] if r[m] is not None else np.nan for m in metrics] for r in rows])*100
    fig,ax=plt.subplots(figsize=(10,5))
    ax.imshow(np.ma.masked_invalid(matrix),cmap='Blues',vmin=0,vmax=100,aspect='auto')
    for i in range(len(rows)):
        for j in range(len(metrics)):
            val=matrix[i,j]
            ax.text(j,i,f'{val:.2f}%' if np.isfinite(val) else 'Unavailable',ha='center',va='center',
                    color='white' if val>65 else 'black')
    ax.set_xticks(range(4),['Accuracy','Macro F1','Balanced accuracy','Majority accuracy'])
    ax.set_yticks(range(4),[r['source']+' — '+r['task'] for r in rows])
    ax.set_title('Measured SWELL and live results — separate evaluations')
    fig.text(.5,.025,f"SWELL: mean across 25 people | Live: {live['matched_checkins']} check-ins; preliminary | No pooled score",ha='center',fontsize=9)
    fig.tight_layout(rect=(0,.07,1,1)); fig.savefig(out/'metrics_matrix.png',dpi=170); plt.close(fig)
    shutil.copy2(args.live_report/'load_confusion.png',out/'live_load_confusion.png')
    for name in ['condition_confusion_loso.png','load_confusion_loso.png']:
        shutil.copy2(REPORTS/name,out/('swell_'+name))
    lines=['# Measured SWELL + real-user results', '',
           'This report brings both evaluations together. It does not report a pooled accuracy or a newly trained combined model.', '',
           f"Live window: {live['begin']} through {live['end_exclusive']} (end exclusive). {live['logged_minutes']} logged minutes; {live['active_minutes']} active minutes; {live['matched_checkins']} matched check-ins; {live['unmatched_checkins']} unmatched.", '',
           '| Data | Task | Accuracy | Macro F1 | Balanced accuracy | Majority accuracy |',
           '|---|---|---:|---:|---:|---:|']
    for row in rows:
        lines.append('| '+row['source']+' | '+row['task']+' | '+' | '.join(f'{row[m]:.2%}' if row[m] is not None else 'Unavailable' for m in metrics)+' |')
    lines += ['', '![Measured metrics matrix](metrics_matrix.png)', '',
              '## Confusion matrices', '',
              'Live load (rows actual, columns predicted; low then high):', '',
              '```text\n'+str(np.array(live['confusion_matrix']))+'\n```', '',
              '![Live load confusion](live_load_confusion.png)', '',
              'SWELL condition: original out-of-person test predictions.', '',
              '![SWELL condition confusion](swell_condition_confusion_loso.png)', '',
              'SWELL load: original out-of-person test predictions.', '',
              '![SWELL load confusion](swell_load_confusion_loso.png)', '',
              '## Interpretation', '',
              'SWELL metrics are means across 25 participant folds on minute-level data. Live metrics count check-in events, with predictions averaged over the preceding 15 minutes. SWELL load uses per-person block-rating medians; live labels use the median of check-in ratings in the evaluation window. These are different evaluation protocols, so averaging the scores or adding their confusion matrices would not give a valid combined benchmark.', '',
              'The notebook did not save row-level SWELL out-of-fold predictions to disk. The original SWELL confusion images are included as generated; counts are not reconstructed from summary metrics.', '',
              'The live sample is preliminary personal agreement, not evidence of generalisation or improved performance. Precision and recall for the live evaluation are available in its source summary. Positive alert feedback is a separate usefulness measure, not accuracy.', '',
              'Automatic personal learning is implemented, but at least 20 matched check-ins plus fresh validation are needed before a candidate can be promoted. This report evaluates the existing generic model. Live condition accuracy and a jointly retrained condition model require independently collected true condition labels.', '',
              f"Live source: `{args.live_report.resolve()}`. SWELL sources: `ml/reports/condition_results.csv`, `load_results.csv`, `stressed_results.csv`. Demo artifacts are excluded.", '']
    (out/'REPORT.md').write_text('\n'.join(lines))
    print(out)


if __name__=='__main__':
    main()
