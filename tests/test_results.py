from bibi_reviews import results


def test_current_model_first_then_parent_run_and_old_runs_ignored(tmp_path, monkeypatch):
    def report(run, product):
        folder = tmp_path / run / product
        folder.mkdir(parents=True)
        (folder / 'report.json').write_text('{}', encoding='utf-8')
        return folder

    monkeypatch.setattr(results, 'RESULTS', tmp_path)
    monkeypatch.setattr(results, 'CURRENT_RUNS', ('new', 'parent'))
    rerun = report('new', 'A')
    report('parent', 'A')
    only_parent = report('parent', 'B')
    report('old-model', 'C')
    (tmp_path / 'parent' / 'D').mkdir()  # no report.json: not a result

    assert results.current_results() == {'A': rerun, 'B': only_parent}
