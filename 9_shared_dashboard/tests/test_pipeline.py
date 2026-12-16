"""Lightweight adapter contracts. These tests do not execute or validate GPU inference."""
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

WORKER = Path(__file__).resolve().parents[1] / 'analysis-worker'
sys.path.insert(0, str(WORKER))
import pipeline
import export_snapshot


def upload(**changes):
    row = dict(pid='p', name='Fish', r=2, txt='display text', raw_txt=' raw\ntext ',
               t=1767225600000, m1=0, photo=0, rel=0)
    row.update(changes)
    return ['#r1', row]


class LocalBackend(pipeline.Pipeline):
    """Subprocess boundary fixture: no models, networking or heavy imports."""
    analysis_calls = 0
    fail_export = True

    def _preflight(self):
        self.model_id = 'fixture-model'

    def _runtime(self):
        root = self.cache / 'runtime'
        root.mkdir(parents=True, exist_ok=True)
        return root

    def _child(self, runtime, phase, *args):
        product = runtime / '6_analysis/results/daily/p'
        if phase == 'prepare':
            pipeline.write_json(runtime / 'input-index.json', dict(until='2026-01-01', products={
                'p': dict(fingerprint='stable-content-and-links', reviews=1)}))
        elif phase == 'analyze':
            self.analysis_calls += 1
            product.mkdir(parents=True)
            pipeline.write_json(product / 'report.json', dict(joint_model={'checkpoint_id': 'fixture-model'}))
            (product / 'units.jsonl').write_text('', encoding='utf-8')
        elif phase == 'graph':
            pipeline.write_json(product / 'graph.json', dict(nodes=[]))
        elif phase == 'export':
            if self.fail_export:
                raise RuntimeError('export interrupted')
            out = Path(args[0])
            pipeline.write_json(out / 'asp.json', dict(p={'p': {}}, shard={'p': 0}))
            pipeline.write_json(out / 'mdl.json', dict(p={'p': {}}))
            pipeline.write_json(out / 'm/s00.json', {'p': {'nd': []}})
            pipeline.write_json(out / 'mk/s00.json', {'p': {'n': [], 'p': []}})
            pipeline.write_json(out / 'fl/s00.json', {'p': {'u': [], 'g': {}}})


class InputContracts(unittest.TestCase):
    def test_unsafe_product_ids_are_rejected_in_uploads_and_baseline(self):
        for pid in ('../../escape', '--all', 'C:\\outside\\data', '/absolute', '..', '-option'):
            with self.subTest(pid=pid):
                with self.assertRaisesRegex(ValueError, 'product ID'):
                    pipeline.normalize_uploads([upload(pid=pid)])
                with self.assertRaisesRegex(ValueError, 'product ID'):
                    pipeline.merge_records([dict(review_id='r', product_id=pid)], [])

    def test_raw_text_and_exact_identity_survive_normalization(self):
        row = pipeline.normalize_uploads([upload()])[0]
        self.assertEqual(row['review_id'], 'r1')
        self.assertEqual(row['review_text_raw'], ' raw\ntext ')
        self.assertEqual(row['created_at'], '2026-01-01T09:00:00+09:00')

    def test_followup_requires_known_related_id_without_guessing(self):
        with self.assertRaisesRegex(ValueError, 'related_review_id'):
            pipeline.normalize_uploads([upload(m1=1, rel=1)])
        row = pipeline.normalize_uploads([upload(m1=1, rel=1, related_review_id='original')])[0]
        self.assertEqual(row['review_group_id'], 'review:original')

    def test_unlinked_followup_uses_own_purchase(self):
        row = pipeline.normalize_uploads([upload(m1=1, rel=0)])[0]
        self.assertEqual(row['review_group_id'], 'review:r1')

    def test_missing_identity_cannot_silently_duplicate_baseline(self):
        entry = upload(); entry[0] = 'p|date|text'
        with self.assertRaisesRegex(ValueError, 'review_id'):
            pipeline.normalize_uploads([entry])

    def test_distinct_stored_keys_keep_only_first_review_and_matching_claude_input(self):
        first = upload(review_id=' r1 ', raw_txt='accepted first body')
        first[0] = 'legacy-review-key'
        duplicate = upload(review_id='r1', raw_txt='different duplicate body')
        fresh = ['#r2', dict(upload()[1], review_id='r2', raw_txt='different genuine review')]
        rows = [first, duplicate, fresh]
        normalized = pipeline.normalize_uploads(rows)
        self.assertEqual([(row['review_id'], row['review_text_raw']) for row in normalized],
                         [('r1', 'accepted first body'), ('r2', 'different genuine review')])
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as tmp, patch.dict(
                os.environ, {'BIBI_HYBRID_MODE': 'claude-subscription-post', 'BIBI_HYBRID_EPOCH': 'legacy-dedup'}):
            cache = Path(tmp) / 'pipeline'
            pipeline._shadow_upload_candidates(cache, [], [])
            candidates = pipeline._shadow_upload_candidates(cache, rows, normalized)
            self.assertEqual(candidates, {'p': {'r1': pipeline.text_digest('accepted first body'),
                                                'r2': pipeline.text_digest('different genuine review')}})
            first[1]['txt'] = first[1].pop('raw_txt')
            duplicate[1]['raw_txt'] = first[1]['txt']
            candidates = pipeline._shadow_upload_candidates(cache, rows, pipeline.normalize_uploads(rows))
            self.assertEqual(candidates, {'p': {'r2': pipeline.text_digest('different genuine review')}})

    def test_duplicate_review_still_validates_product_id_key_and_body(self):
        first = upload(review_id='r1')
        for duplicate, error in (
                (['legacy-product', dict(first[1], pid='other')], 'different product'),
                (['#wrong', dict(first[1])], 'key and review_id disagree'),
                (['legacy-invalid-body', dict(first[1], raw_txt=None)], 'raw_txt/txt must be text')):
            with self.subTest(key=duplicate[0]), self.assertRaisesRegex(ValueError, error):
                pipeline.normalize_uploads([first, duplicate])

    def test_deduplicates_exact_ids_without_cutoff_filtering_or_source_mutation(self):
        baseline = [dict(review_id='r1', product_id='p', review_text_raw='old')]
        additions = [dict(review_id='r1', product_id='p', review_text_raw='changed'),
                     dict(review_id='r2', product_id='p', review_text_raw='older but absent')]
        merged = pipeline.merge_records(baseline, additions)
        self.assertEqual({r['review_id']: r['review_text_raw'] for r in merged},
                         {'r1': 'changed', 'r2': 'older but absent'})
        self.assertEqual(baseline[0]['review_text_raw'], 'old')

    def test_id_reuse_for_different_product_is_actionable(self):
        with self.assertRaisesRegex(ValueError, 'product'):
            pipeline.merge_records([dict(review_id='x', product_id='a')],
                                   [dict(review_id='x', product_id='b')])

    def test_purchase_copy40_rule_is_per_product_and_stable(self):
        long = '가' * 40
        rows = [dict(review_id='b', product_id='p', created_at='2026-01-02',
                     review_text_raw=long, review_group_id='review:b'),
                dict(review_id='a', product_id='p', created_at='2026-01-01',
                     review_text_raw=long, review_group_id='review:original'),
                dict(review_id='c', product_id='other', created_at='2026-01-01',
                     review_text_raw=long, review_group_id='review:c')]
        clean = pipeline.prepare_text(rows, lambda text: text)
        self.assertEqual({r['review_id']: r['purchase_id'] for r in clean},
                         {'a': 'review:original', 'b': 'review:original', 'c': 'review:c'})
        self.assertNotIn('purchase_id', rows[0])

    def test_fingerprint_includes_raw_text_links_model_source_and_is_order_independent(self):
        rows = [dict(review_id='a', review_text_raw='a', purchase_id='review:a'),
                dict(review_id='b', review_text_raw='b', purchase_id='review:b')]
        original = pipeline.content_fingerprint(rows, 'model', 'source')
        self.assertEqual(original, pipeline.content_fingerprint(rows[::-1], 'model', 'source'))
        for changed in [dict(rows[0], purchase_id='review:b'), dict(rows[0], review_text_raw='a\n')]:
            self.assertNotEqual(original, pipeline.content_fingerprint([changed, rows[1]], 'model', 'source'))
        self.assertNotEqual(original, pipeline.content_fingerprint(rows, 'other', 'source'))
        self.assertNotEqual(original, pipeline.content_fingerprint(rows, 'model', 'other'))


class CacheContracts(unittest.TestCase):
    def test_unsafe_product_is_rejected_before_spawning_or_creating_log(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as tmp:
            root = Path(tmp)
            adapter = pipeline.Pipeline(root / 'source', root / 'cache', lambda *args: None)
            with patch.object(pipeline.subprocess, 'run') as spawn:
                with self.assertRaisesRegex(ValueError, 'product ID'):
                    adapter._child(root / 'runtime', 'analyze', '--all')
            spawn.assert_not_called()
            self.assertFalse((root / 'cache').exists())

    def test_unsafe_input_index_is_rejected_before_result_directory_or_analysis(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as tmp:
            root = Path(tmp)
            adapter = LocalBackend(root / 'source', root / 'cache', lambda *args: None)
            original = adapter._child
            def unsafe_index(runtime, phase, *args):
                original(runtime, phase, *args)
                if phase == 'prepare':
                    pipeline.write_json(runtime / 'input-index.json', dict(until='2026-01-01',
                        products={'../../escape': dict(fingerprint='fixture', reviews=1)}))
            with patch.object(adapter, '_child', side_effect=unsafe_index):
                with self.assertRaisesRegex(ValueError, 'product ID'):
                    adapter.run([upload()], 0, root / 'output')
            self.assertEqual(adapter.analysis_calls, 0)
            self.assertFalse((root / 'cache/runtime/6_analysis/results/daily').exists())
            self.assertFalse((root / 'output').exists())

    def test_stateless_normalize_module_needs_no_config_but_pooling_does(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as tmp:
            folder = Path(tmp) / pipeline.KURE_SNAPSHOT
            folder.mkdir()
            for name in ('config.json', 'tokenizer_config.json', 'tokenizer.json'):
                (folder / name).write_text('{}')
            (folder / 'model.safetensors').write_bytes(b'fixture-real-file')
            modules = [dict(path='', type='sentence_transformers.models.Transformer'),
                       dict(path='1_Pooling', type='sentence_transformers.models.Pooling'),
                       dict(path='2_Normalize', type='sentence_transformers.models.Normalize')]
            (folder / 'modules.json').write_text(json.dumps(modules))
            (folder / '1_Pooling').mkdir()
            (folder / '1_Pooling/config.json').write_text('{}')
            self.assertEqual(pipeline.require_kure_snapshot(folder), folder)
            (folder / '1_Pooling/config.json').unlink()
            with self.assertRaisesRegex(RuntimeError, '1_Pooling'):
                pipeline.require_kure_snapshot(folder)

    def test_pipeline_preflight_rejects_missing_kure_before_reading_dataset_or_writing_cache(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as tmp:
            root = Path(tmp)
            adapter = pipeline.Pipeline(root / 'source', root / 'cache', lambda *args: None)
            with patch.object(pipeline.subprocess, 'check_output', side_effect=[pipeline.SOURCE_COMMIT, '']), \
                    patch.object(pipeline.Path, 'home', return_value=root / 'home'):
                with self.assertRaisesRegex(RuntimeError, 'KURE.*setup_models'):
                    adapter._preflight()
            self.assertFalse((root / 'cache').exists())

    def test_missing_kure_snapshot_fails_before_inference_with_setup_action(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as tmp:
            with self.assertRaisesRegex(RuntimeError, 'KURE.*setup_models'):
                pipeline.require_kure_snapshot(Path(tmp) / pipeline.KURE_SNAPSHOT)

    def test_kure_preflight_rejects_unmaterialized_weight_shards(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as tmp:
            folder = Path(tmp) / pipeline.KURE_SNAPSHOT
            folder.mkdir()
            for name in ('config.json', 'modules.json', 'tokenizer_config.json', 'tokenizer.json'):
                (folder / name).write_text('{}')
            (folder / 'model.safetensors').write_text('version https://git-lfs.github.com/spec/v1\noid sha256:abc\nsize 1000\n')
            with self.assertRaisesRegex(RuntimeError, 'LFS'):
                pipeline.require_kure_snapshot(folder)

    def test_explicit_cpu_device_and_auto_are_supported_without_importing_torch(self):
        self.assertEqual(pipeline.inference_device({'BIBI_DEVICE': 'cpu'}), 'cpu')
        self.assertEqual(pipeline.inference_device({}), None)
        with self.assertRaisesRegex(ValueError, 'BIBI_DEVICE'):
            pipeline.inference_device({'BIBI_DEVICE': 'bogus'})

    def test_failed_export_leaves_no_final_assets_and_retry_resumes_product_boundary(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as tmp:
            root = Path(tmp)
            adapter = LocalBackend(root / 'source', root / 'cache', lambda *args: None)
            output = root / 'output'
            with self.assertRaisesRegex(RuntimeError, 'export interrupted'):
                adapter.run([upload()], 0, output)
            self.assertFalse(output.exists())
            self.assertEqual(adapter.analysis_calls, 1)
            adapter.fail_export = False
            meta = adapter.run([upload()], 0, output)
            self.assertEqual(adapter.analysis_calls, 1)
            self.assertEqual(meta['products'], 1)
            self.assertTrue(export_snapshot.validate_snapshot(output, {'p'}))
            self.assertEqual(set(p.relative_to(output).as_posix() for p in output.rglob('*') if p.is_file()),
                             {'mdl.json', 'asp.json', 'm/s00.json', 'mk/s00.json', 'fl/s00.json'})

    def test_only_completed_hash_verified_products_can_resume(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as tmp:
            root = Path(tmp); folder = root / 'result'; folder.mkdir()
            (folder / 'report.json').write_text('{"units":0}', encoding='utf-8')
            (folder / 'units.jsonl').write_text('', encoding='utf-8')
            cache = pipeline.ProductCache(root / 'cache')
            self.assertIsNone(cache.get('p', 'fingerprint'))
            cache.put('p', 'fingerprint', folder)
            self.assertTrue(cache.get('p', 'fingerprint').is_dir())
            self.assertIsNone(cache.get('p', 'changed-link'))
            (cache.get('p', 'fingerprint') / 'report.json').write_text('{}', encoding='utf-8')
            self.assertIsNone(cache.get('p', 'fingerprint'))

    def test_lfs_pointer_guard_does_not_treat_pointer_as_actual_model(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as tmp:
            pointer = Path(tmp) / 'model.bin'
            pointer.write_text('version https://git-lfs.github.com/spec/v1\noid sha256:abc\nsize 1000\n')
            with self.assertRaisesRegex(RuntimeError, 'LFS'):
                pipeline.require_actual_file(pointer)


class ExportContracts(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec('pandas') and importlib.util.find_spec('pyarrow'),
                         'The analysis PC requires pandas and PyArrow for Parquet exports.')
    def test_published_reviews_follow_final_units_and_canonical_parquet_across_runs(self):
        import pandas as pd

        with tempfile.TemporaryDirectory(dir=WORKER.parent) as tmp:
            base = Path(tmp)
            runtime = base / 'runtime'
            output = base / 'export'
            result = base / 'product-result'
            export_snapshot.dump(runtime / 'input-index.json', {'products': {'fixture': {}}})
            export_snapshot.dump(runtime / 'uploads.json', [{'review_id': 'added'}])
            export_snapshot.dump(runtime / 'provenance.json', {})
            parquet = runtime / pipeline.CANONICAL
            parquet.parent.mkdir(parents=True)
            pd.DataFrame([
                dict(review_id='base', product_id='fixture', rating=5, created_at='2026-11-03', review_text_raw='original A'),
                dict(review_id='added', product_id='fixture', rating=4, created_at='2026-11-04', review_text_raw=' original B\n'),
                dict(review_id='low', product_id='fixture', rating=2, created_at='2026-11-04', review_text_raw='original C'),
            ]).to_parquet(parquet, index=False)
            export_snapshot.dump(result / 'report.json', dict(product_id='fixture', product_name='fixture',
                                 buckets={}, aspects=[], voices=3, reviews=3))
            export_snapshot.dump(result / 'graph.json', dict(nodes=[], links=[], clusters=[], quotes=[], complaint_reviews=0))
            export_snapshot.dump(result / 'keywords.json', {})
            api = SimpleNamespace(catalogue=lambda: {'fixture': {}}, STAFF_DEFINITIONS={}, MIN_RANKED_OPINIONS=100,
                    aspect_profile=lambda: {'aspects': [{'code': 'packaging', 'name': '포장'}, {'code': 'price', 'name': '가격'}]},
                    summary=lambda report: {}, insights=lambda: dict(data_until='2026-11-04', recent_months=[],
                    rising_products=[], highest=[], rising_groups=[], rising_aspects=[]))
            modules = {'api': api, 'bibi_reviews.results': SimpleNamespace(current_results=lambda: {'fixture': result})}
            units = [dict(review_id=rid, product_id='fixture', unit='model evidence ' + rid,
                          aspect_sentiments={'packaging': 'NEG'}) for rid in ('base', 'added', 'low')]
            with patch.dict(sys.modules, modules), patch.object(export_snapshot, '_model_product', return_value={}):
                for correction in (False, True):
                    if correction:
                        units[0]['aspect_sentiments'] = {'packaging': 'POS'}
                        units[1]['aspect_sentiments'] = {'price': 'NEG'}
                    (result / 'units.jsonl').write_text('\n'.join(map(json.dumps, units)), encoding='utf-8')
                    export_snapshot.export_runtime(runtime, output, 'fixture-checkpoint')
                    self.assertTrue(export_snapshot.validate_snapshot(output, {'fixture'}))
                    summary = export_snapshot.load(output / 'mdl.json')['high_rating_complaints']
                    rows = export_snapshot.load(output / 'fl/s00.json')['fixture']['high_rating_complaints']
                    self.assertEqual((summary['analyzed'], summary['uploaded_at_analysis']), (3, 1))
                    self.assertEqual([row['id'] for row in rows], ['added'] if correction else ['added', 'base'])
                    expected_reason = 'price' if correction else 'packaging'
                    self.assertEqual(rows[0]['text'], ' original B\n')
                    self.assertEqual(rows[0]['reasons'], {expected_reason: ['model evidence added']})
                    self.assertEqual(summary['products']['fixture'][0], ['added', '2026-11-04', 4,
                                                                         [expected_reason], [], True])

    def test_combined_model_index_references_final_evidence_and_deduplicates_reviews(self):
        row = dict(id='a', pid='p', date='2026-10-02', rating=5, text='포장이 찢어져 아쉬워요.',
                   reasons={'packaging':['포장이 찢어져']}, subreasons={})
        other = dict(id='b', pid='q', date='2026-10-03', rating=4, text='무게가 부족해요.',
                     reasons={'quantity':['무게가 부족해요.']}, subreasons={'weight':['무게가 부족해요.']})
        products = {'p':{'full':'상품 하나','c':'새우'}, 'q':{'full':'상품 둘','c':'생선'}}
        sources = {'p':{'high_rating_complaints':[row]},'q':{'high_rating_complaints':[other]}}
        result = export_snapshot.high_rating_index(sources, products, {'p':1,'q':2}, 13, {'b','unflagged'})
        self.assertEqual((result['analyzed'],result['uploaded_at_analysis']), (13,2))
        self.assertEqual(result['products']['p'], [['a','2026-10-02',5,['packaging'],[],False]])
        self.assertEqual(result['products']['q'], [['b','2026-10-03',4,['quantity'],['weight'],True]])
        self.assertEqual(result['catalogue']['p'], ['상품 하나','새우',1])
        with self.assertRaisesRegex(ValueError, 'category'):
            export_snapshot.high_rating_index(sources, {**products,'p':{'full':'상품 하나','c':None}},
                                              {'p':1,'q':2}, 13, {'b'})
        sources['p']['high_rating_complaints'] = []
        after_dismissal = export_snapshot.high_rating_index(sources, products, {'p':1,'q':2}, 13, {'b'})
        self.assertNotIn('p',after_dismissal['products'])
        self.assertNotIn('p',after_dismissal['catalogue'])
        sources['p']['high_rating_complaints'] = [{**row,'id':'b'}]
        with self.assertRaisesRegex(ValueError,'repeated|duplicate'):
            export_snapshot.high_rating_index(sources, products, {'p':1,'q':2}, 13, {'b'})

    def test_complete_worker_snapshot_rejects_a_missing_four_star_original(self):
        def write(root, name, value):
            pipeline.write_json(root / name, value)
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as tmp:
            root = Path(tmp)
            write(root, 'asp.json', {'p':{'p':{}}, 'shard':{'p':0}})
            write(root, 'mdl.json', {'p':{'p':{}},'high_rating_complaints':{
                'schema':1,'analyzed':1,'uploaded_at_analysis':1,
                'products':{'p':[['r','2026-11-02',4,['taste'],[],True]]},'catalogue':{'p':['상품','기타',0]}}})
            write(root, 'm/s00.json', {'p':{'nd':[]}})
            write(root, 'mk/s00.json', {'p':{}})
            write(root, 'fl/s00.json', {'p':{'u':[],'high_rating_complaints':[]}})
            with self.assertRaisesRegex(ValueError,'high.rating'):
                export_snapshot.validate_snapshot(root, {'p'})

    def test_existing_catalogue_overrides_new_name_category_and_keeps_names(self):
        catalogue = {'products': {'p': {'name': 'Original full', 'short': 'Original short', 'cat': 'Original category'}},
                     'rules': [['New category', '새우']]}
        known = export_snapshot.product_metadata('p', '새우 renamed', '-', catalogue)
        self.assertEqual(known, dict(nm='Original short', full='Original full', c='Original category', top=True))
        self.assertEqual(export_snapshot.product_metadata('new', '새우 900g', '-', catalogue)['c'], 'New category')

    def test_upstream_unclassified_products_keep_dashboard_category_filters_working(self):
        self.assertEqual(export_snapshot.product_category('모짜렐라 치즈스틱 1kg', '-'), '간편식')
        self.assertEqual(export_snapshot.product_category('모짜렐라 치즈스틱 1kg', 'existing'), 'existing')

    def test_dashboard_category_mapping_covers_known_and_upload_only_products(self):
        catalogue = export_snapshot.load(WORKER / 'catalogue.json')
        products = catalogue['products']
        for pid, source in products.items():
            actual = export_snapshot.product_metadata(pid, 'changed name', None, catalogue)['c']
            self.assertEqual(actual, source['cat'])
            self.assertTrue(isinstance(actual, str) and actual.strip() and actual != '-')
        self.assertEqual(export_snapshot.product_metadata('new-item', '흰다리 새우', None, catalogue)['c'], '새우')
        self.assertEqual(export_snapshot.product_metadata('new-item', '신상품', None, catalogue)['c'], '기타')
        for missing in (None, '', '  ', '-'):
            partial = {'products': {'p':{'name':'흰다리 새우','cat':missing}}, 'rules':catalogue['rules']}
            self.assertEqual(export_snapshot.product_metadata('p', 'changed name', None, partial)['c'], '새우')

    def test_validation_refuses_partial_product_snapshot(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as tmp:
            root = Path(tmp)
            (root / 'asp.json').write_text(json.dumps(dict(p={'p': {}}, shard={'p': 0})))
            (root / 'mdl.json').write_text(json.dumps(dict(p={'p': {}})))
            with self.assertRaisesRegex(ValueError, 'Incomplete m'):
                export_snapshot.validate_snapshot(root, {'p'})

    def test_result_validation_rejects_changed_purchase_links(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as tmp:
            root = Path(tmp)
            (root / 'report.json').write_text(json.dumps(dict(reviews=1, units=1,
                joint_model={'checkpoint_id': 'actual'})))
            unit = dict(review_id='r', analysis_text='salty', unit='salty', start=0, end=5,
                        voice='review:wrong')
            (root / 'units.jsonl').write_text(json.dumps(unit) + '\n')
            with self.assertRaisesRegex(ValueError, 'purchase provenance'):
                pipeline._validate_result(root, {'r': dict(analysis_text='salty', purchase_id='review:r')}, 'actual')

    def test_flow_links_followup_voice_to_graph_node_and_preserves_real_topics(self):
        report = {'buckets': {'taste|NEG': {'groups': [dict(topic=7, voices=3,
                    keywords=['salty'], representative=['too salty'])]}}}
        units = [dict(review_id='followup', voice='review:original', unit='too salty',
                      aspect_sentiments={'taste': 'NEG'}, groups={'taste': 7})]
        graph = {'nodes': [dict(id='original', complaint=['too salty'])]}
        flow = export_snapshot.flow_asset(report, graph, units, {'taste': 0})
        self.assertEqual(flow, {'u': [[[[0, 7]]]], 'g': {'0N': [[7, 3, ['salty'], ['too salty']]]}})

    def test_map_nodes_and_quotes_use_matching_day_and_neighbor_indices(self):
        graph = dict(complaint_reviews=1, nodes=[dict(id='a', x=1.04, y=2, cluster=None,
            date='2025-01-02', aspects=['taste'], text='raw', complaint=['salty'])],
            clusters=[], links=[], quotes=[dict(id='a', date='2025-01-02', cluster=None,
            aspects=['taste'], text='salty')])
        result = export_snapshot.map_asset(graph, {'taste': 0})
        self.assertEqual(result['nd'], [[1.0, 2, -1, 1, 1, 'raw', ['salty'], []]])
        self.assertEqual(result['q'], [[1, -1, 1, None, 0]])


if __name__ == '__main__':
    unittest.main()
