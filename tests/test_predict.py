import importlib.util
import json
from pathlib import Path
import sys

from test_joint_inference import AspectModel


def test_preview_cli_writes_summary_with_current_joint_model(monkeypatch, tmp_path):
    path = Path(__file__).resolve().parents[1] / '6_analysis/predict.py'
    spec = importlib.util.spec_from_file_location('predict_cli', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    source, output = tmp_path / 'reviews.jsonl', tmp_path / 'output'
    source.write_text(json.dumps({'product_id': 'p', 'review_id': 'r', 'analysis_text': '비싸요'}), encoding='utf-8')
    monkeypatch.setattr(module.JointModel, 'load', lambda *args, **kwargs: AspectModel())
    monkeypatch.setattr(module, 'segment_reviews', lambda rows: [{**rows[0], 'unit': rows[0]['analysis_text']}])
    monkeypatch.setattr(sys, 'argv', ['predict.py', '--input', str(source), '--output', str(output)])
    module.main()
    summary = json.loads((output / 'summary.json').read_text(encoding='utf-8'))
    assert summary['sentiment_count_basis'] == 'aspect_opinions'
    assert {(r['aspect'], r['sentiment']) for r in summary['buckets']} == {('freshness', 'POS'), ('price', 'NEG')}
