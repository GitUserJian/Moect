"""Only a failed, freshly generated snapshot can be opened in explicitly partial mode."""
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from core import storage
from core.data import Archive
from core.diagnostics import write_report
from core.service import Service
from tests.test_core import fixture, SESSION


class PartialSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.service = Service(Path('ui'), self.root/'state')
        self.addCleanup(self.service.shutdown)
        self.previous = self.root/'previous'
        fixture(self.previous, count=4)
        self.service.import_archive(self.previous)
        self.lib = fixture(self.root/'snapshot', count=12)
        self.lib['account_dir'] = str(self.root/'account')
        self.bad = Path(self.lib['root'])/'message'/'message_1.db'

    def inspect(self):
        job = self.service._new_job('connect', 'synthetic')
        self.service._run(job, lambda: self.service._inspect_snapshot(job, self.lib, lambda: None))
        self.assertEqual(job['status'], 'failed')
        self.assertEqual(self.service.library['root'], str(self.previous))
        return job

    def test_confirmation_scope_and_rollback(self):
        self.bad.write_bytes(b'damaged')
        job = self.inspect()
        self.assertEqual(job.get('error_code'), 'partial_snapshot')
        self.assertTrue(self.service.state()['tasks'][0]['can_open_partial'])
        self.assertIn('message_1.db', job['detail'])
        with self.assertRaises(ValueError):
            self.service.open_partial('old')
        report = Path(write_report(self.service, self.root, job['id'])['path']).read_text(encoding='utf-8')
        self.assertNotIn('message_1.db', report)
        self.assertNotIn('account_dir', report)
        self.assertEqual(json.loads(report)['tasks'][0]['diagnostic']['unreadable_shards'], 1)
        state = self.service.call('open_partial', {'id': job['id']})
        self.assertEqual(state['library']['partial_shards'], 1)
        with closing(self.service.archive()) as archive:
            self.assertEqual(archive.message_count(SESSION, {}), 6)
        self.assertEqual(self.bad.read_bytes(), b'damaged')
        with self.assertRaises(ValueError):
            self.service.preview_incremental(folder=self.root)
        with self.assertRaises(ValueError):
            self.service.open_partial(job['id'])
        self.service.import_archive(self.previous)
        self.assertFalse(self.service.state()['library'].get('partial_shards'))

    def test_partial_export_is_labeled_and_is_not_an_incremental_base(self):
        self.bad.write_bytes(b'broken')
        job = self.inspect()
        self.service.open_partial(job['id'])
        self.service.config['export_dir'] = str(self.root/'output')
        with patch.object(self.service.pool, 'submit') as submit:
            self.service.call('export', {'sessions':[SESSION], 'format':'html', 'archiveZip':False})
        run, export, work = submit.call_args.args
        run(export, work)
        self.assertEqual(export['status'], 'completed', export['detail'])
        self.assertEqual(export['count'], 6)
        self.assertEqual(export['partial_shards'], 1)
        self.assertIn('部分记录', export['folder'])
        self.assertFalse(export['incremental'])
        self.assertIn('不完整',export['detail'])

    def test_incomplete_table_layout_and_other_shards_stay_strict(self):
        self.bad.unlink()
        with closing(sqlite3.connect(self.bad)) as db, db:
            db.execute('CREATE TABLE TimeStamp (id INTEGER)')
            db.execute('CREATE TABLE wcdb_builtin_compression_record (id INTEGER)')
        job = self.inspect()
        self.assertEqual(job['diagnostic']['schema_shards'], 1)
        self.bad.with_name('message_0.db').write_bytes(b'late failure')
        with self.assertRaises(ValueError):
            self.service.open_partial(job['id'])
        self.assertEqual(self.service.library['root'], str(self.previous))

    def test_all_damaged_cannot_be_opened(self):
        self.bad.write_bytes(b'')
        self.bad.with_name('message_0.db').write_bytes(b'')
        job = self.inspect()
        self.assertEqual(job.get('error_code'), 'no_readable_messages')
        self.assertFalse(self.service.state()['tasks'][0].get('can_open_partial'))
        with self.assertRaises(ValueError):
            self.service.open_partial(job['id'])

    def test_an_empty_table_in_the_only_surviving_shard_is_not_a_usable_chat(self):
        self.bad.write_bytes(b'corrupt')
        with closing(sqlite3.connect(self.bad.with_name('message_0.db'))) as db, db:
            table = db.execute("SELECT name FROM sqlite_master WHERE name LIKE 'Msg_%'").fetchone()[0]
            db.execute(f'DELETE FROM "{table}"')
        self.assertEqual(self.inspect()['error_code'], 'no_readable_messages')
        self.assertIsNone(self.service._pending_partial)

    def test_previous_failure_cannot_restore_after_sign_out(self):
        self.bad.write_bytes(b'corrupt')
        job = self.inspect()
        self.service.logout()
        with self.assertRaises(ValueError):
            self.service.open_partial(job['id'])
        self.assertIsNone(self.service.library)

    def test_delete_invalidates_button_and_failed_save_preserves_original(self):
        self.bad.write_bytes(b'broken')
        job = self.inspect()
        with patch.object(self.service, 'save', side_effect=OSError('write failed')), self.assertRaises(OSError):
            self.service.open_partial(job['id'])
        self.assertEqual(self.service.library['root'], str(self.previous))
        self.assertEqual(self.service.config['library']['root'], str(self.previous))
        self.assertTrue(self.service.state()['tasks'][0]['can_open_partial'])
        self.service.delete_tasks({'ids':[job['id']]})
        self.assertIsNone(self.service._pending_partial)
        with self.assertRaises(ValueError):
            self.service.open_partial(job['id'])

    def test_accepted_partial_view_remains_labeled_after_restart(self):
        self.bad.write_bytes(b'broken')
        job = self.inspect()
        self.service.open_partial(job['id'])
        self.service.shutdown()
        reopened = Service(Path('ui'), self.root/'state')
        self.addCleanup(reopened.shutdown)
        self.assertEqual(reopened.state()['library']['partial_shards'], 1)
        with reopened.read_archive() as archive:
            self.assertEqual(archive.message_count(SESSION, {}), 6)
        with self.assertRaises(ValueError):
            reopened.import_archive(self.lib['root'])
        self.assertFalse(any(t.get('can_open_partial') for t in reopened.state()['tasks']))

    def pending_snapshot(self):
        job = self.service._new_job('connect','synthetic')
        path = self.service.storage_root/'archives'/('a'*16)/('snapshot_'+job['id'][:12])
        library = fixture(path, count=6)
        (path/'message'/'message_1.db').write_bytes(b'bad')
        self.service._run(job, lambda: self.service._inspect_snapshot(job, library, lambda: None))
        self.assertEqual(job['error_code'], 'partial_snapshot')
        return job, path

    def test_migration_keeps_pending_snapshot_available_after_cleanup(self):
        job, _ = self.pending_snapshot()
        move = self.service._new_job('storage_migrate', 'synthetic')
        self.service._run(move, lambda: storage.migrate(self.service, self.root/'target', move))
        self.assertEqual(move['status'], 'completed', move['detail'])
        self.assertTrue(self.service.public_task(job).get('can_open_partial'))
        cleanup = self.service._new_job('storage_cleanup', 'synthetic cleanup')
        self.service._run(cleanup, lambda: storage.cleanup(self.service, cleanup))
        self.assertEqual(cleanup['status'], 'completed', cleanup['detail'])
        self.assertEqual(self.service.library['root'], str(self.previous))
        self.service.open_partial(job['id'])
        self.assertTrue(Path(self.service.library['root']).is_relative_to(self.service.storage_root))
        with self.service.read_archive() as archive:
            self.assertEqual(archive.message_count(SESSION, {}), 3)

    def test_migration_does_not_revalidate_a_changed_pending_snapshot(self):
        job, path = self.pending_snapshot()
        (path/'message'/'message_1.db').write_bytes(b'replaced')
        move = self.service._new_job('storage_migrate', 'synthetic')
        self.service._run(move, lambda: storage.migrate(self.service, self.root/'target', move))
        self.assertEqual(move['status'], 'completed', move['detail'])
        with self.assertRaisesRegex(ValueError, '变化'):
            self.service.open_partial(job['id'])
        self.assertEqual(self.service.library['root'], str(self.previous))

    def test_pending_snapshot_is_protected_until_a_retry(self):
        job, path = self.pending_snapshot()
        cleanup = self.service._new_job('storage_cleanup', 'synthetic cleanup')
        self.service._run(cleanup, lambda: storage.cleanup(self.service, cleanup))
        self.assertEqual(cleanup['status'], 'completed')
        self.assertTrue(path.exists())
        pending, self.service._pending_partial = self.service._pending_partial, None
        (path/'unrelated.txt').write_text('kept', encoding='utf-8')
        storage.discard_pending_snapshot(self.service, pending, lambda: None)
        self.assertTrue((path/'unrelated.txt').exists())
        (path/'unrelated.txt').unlink()
        storage.discard_pending_snapshot(self.service, (job['id'], {'root':str(self.previous)}), lambda: None)
        self.assertTrue(self.previous.exists())
        storage.discard_pending_snapshot(self.service, pending, lambda: None)
        self.assertFalse(path.exists())

    def test_listed_initialized_shard_preserves_all_chats_through_restart_and_growth(self):
        from wx4.reader import Wx4Data
        table = Wx4Data.msg_table_for(SESSION)
        first = self.bad.with_name('message_0.db')
        # A real message_0 can have a different catalog and no TimeStamp table.
        with closing(sqlite3.connect(first)) as db, db, closing(sqlite3.connect(self.bad)) as other:
            db.executemany(f'INSERT INTO "{table}" VALUES(?,?,?,?,?,?,?,?,?)',
                           other.execute(f'SELECT * FROM "{table}"'))
        self.bad.unlink()
        with closing(sqlite3.connect(self.bad)) as db, db:
            db.executescript('CREATE TABLE TimeStamp (id INTEGER PRIMARY KEY, stamp INTEGER);'
                             'INSERT INTO TimeStamp VALUES (1, 42);'
                             'CREATE TABLE wcdb_builtin_compression_record (name TEXT UNIQUE);'
                             'INSERT INTO wcdb_builtin_compression_record VALUES ("init");')
        original = self.bad.read_bytes()
        sources = ['message/message_0.db', 'message/message_1.db', 'message/media_0.db']
        job = self.service._new_job('connect', 'synthetic')
        sessions = self.service._inspect_snapshot(job, self.lib, lambda: None, iter(sources))
        self.assertEqual(len(sessions), 1)
        self.assertNotIn('excluded_shards', self.lib)
        self.assertEqual(len(self.lib['listed_shards']), 2)
        self.service._update(job, status='completed')
        self.service._switch_archive(self.lib)
        self.service.shutdown()
        reopened = Service(Path('ui'), self.root/'state')
        self.addCleanup(reopened.shutdown)
        self.assertEqual(reopened.state()['library']['partial_shards'], 0)
        with reopened.read_archive() as archive:
            self.assertEqual(len(list(archive.messages(SESSION))), 12)
        self.assertEqual(self.bad.read_bytes(), original)
        with closing(sqlite3.connect(self.bad)) as db, db:
            db.execute(f'CREATE TABLE "{table}" (local_id,create_time,message_content)')
            db.execute(f'INSERT INTO "{table}" VALUES (13,1800000004,"new")')
        with self.assertRaisesRegex(ValueError, '已改变'):
            reopened.archive().close()
        current = {k:self.lib[k] for k in ('name','root','wxid','account_dir')}
        new_job = reopened._new_job('connect', 'synthetic')
        reopened._inspect_snapshot(new_job, current, lambda: None, sources)
        self.assertNotIn('listed_shards', current)
        self.assertNotIn('excluded_shards', current)
        with closing(Archive(current)) as archive:
            self.assertEqual(len(list(archive.messages(SESSION))), 13)

    def test_partial_reconnect_keeps_previously_used_shard_until_recovered(self):
        self.service.library.update(account_dir=self.lib['account_dir'])
        account = self.lib['account_dir']
        def refresh(service, folder, mode, owner=account):
            library = fixture(self.root/folder, count=12)
            library['account_dir'] = owner
            path = Path(library['root'])/'message'/'message_1.db'
            sources = ['message/message_0.db', 'message/message_1.db']
            if mode == 'missing':
                path.unlink()
                sources.pop()
            elif mode == 'damaged':
                path.write_bytes(b'broken')
            elif mode == 'mapping':
                path.unlink()
                with closing(sqlite3.connect(path)) as db, db:
                    db.execute('CREATE TABLE Name2Id (user_name TEXT)')
            elif mode != 'complete':
                path.unlink()
                if mode == 'renamed':
                    path = path.with_name('message_1 (copy).db')
                    sources[-1] = 'message/' + path.name
                with closing(sqlite3.connect(path)) as db, db:
                    db.executescript('CREATE TABLE TimeStamp (id INTEGER); INSERT INTO TimeStamp VALUES (42);')
            job = service._new_job('connect', 'synthetic')
            service._run(job, lambda: service._inspect_snapshot(job, library, lambda: None, iter(sources)))
            return job, library

        job, _ = refresh(self.service, 'first', 'init')
        self.assertEqual(job['diagnostic']['previously_used_shards'], 1)
        self.service.open_partial(job['id'])
        self.service.shutdown()
        reopened = Service(Path('ui'), self.root/'state')
        self.addCleanup(reopened.shutdown)
        for mode in ('init', 'damaged', 'missing', 'renamed', 'mapping', 'init-again'):
            with self.subTest(mode=mode):
                job, _ = refresh(reopened, mode, mode)
                self.assertEqual(job.get('error_code'), 'partial_snapshot')
                reopened.open_partial(job['id'])
                self.assertEqual(reopened.state()['library']['partial_shards'], 1)
                with reopened.read_archive() as archive:
                    self.assertEqual(archive.message_count(SESSION, {}), 6)
                with self.assertRaises(ValueError):
                    reopened.preview_incremental(folder=self.root)
        job, _ = refresh(reopened, 'different', 'init', str(self.root/'other-account'))
        self.assertEqual(job['status'], 'completed', job['detail'])
        job, recovered = refresh(reopened, 'recovered', 'complete')
        self.assertEqual(job['status'], 'completed', job['detail'])
        self.assertEqual(recovered['used_shards'], recovered['message_files'])
        reopened._switch_archive(recovered)
        self.assertEqual(reopened.state()['library']['partial_shards'], 0)
        with reopened.read_archive() as archive:
            self.assertEqual(archive.message_count(SESSION, {}), 12)

    def test_legacy_partial_only_preserves_evidence_from_a_live_inventory(self):
        previous = self.service.library
        old = str(Path('message/message_1.db'))
        previous.update(account_dir=self.lib['account_dir'], excluded_shards=[old],
                        message_files=[str(Path('message/message_0.db'))])
        self.bad.unlink()
        with closing(sqlite3.connect(self.bad)) as db, db:
            db.executescript('CREATE TABLE TimeStamp (id INTEGER); INSERT INTO TimeStamp VALUES (42);')
        sources = ['message/message_0.db', 'message/message_1.db']
        for listed in (True, False):
            if listed:
                previous['listed_shards'] = sources
            else:
                previous.pop('listed_shards')
            job = self.service._new_job('connect', 'synthetic')
            self.service._run(job, lambda: self.service._inspect_snapshot(job, self.lib.copy(), lambda: None, sources))
            if listed:
                self.assertEqual(job.get('error_code'), 'partial_snapshot')
            else:
                self.assertEqual(job['status'], 'completed', job['detail'])

    def test_live_refresh_checks_previously_populated_shards_even_when_not_in_inventory(self):
        from wx4.reader import Wx4Data
        table = Wx4Data.msg_table_for(SESSION)
        sources = ['message/message_0.db', 'message/message_1.db', 'message/biz_message_0.db']

        def inspect(name, filename=None, mode=None):
            lib = fixture(self.root/name, count=12)
            lib['account_dir'] = self.lib['account_dir']
            folder = Path(lib['root'])/'message'
            (folder/'biz_message_0.db').write_bytes((folder/'message_1.db').read_bytes())
            if filename:
                path = folder/filename
                if mode == 'empty':
                    with closing(sqlite3.connect(path)) as db, db:
                        db.execute(f'DELETE FROM "{table}"')
                else:
                    path.unlink()
                    if mode != 'missing':
                        with closing(sqlite3.connect(path)) as db, db:
                            db.execute('CREATE TABLE TimeStamp (id INTEGER)' if mode == 'init'
                                       else 'CREATE TABLE Name2Id (user_name TEXT)')
            listed = [rel for rel in sources if (Path(lib['root'])/rel).is_file()]
            job = self.service._new_job('connect', 'synthetic')
            self.service._run(job, lambda: self.service._inspect_snapshot(job, lib, lambda: None, listed))
            return job, lib

        job, original = inspect('complete')
        self.assertEqual(job['status'], 'completed', job['detail'])
        self.service._switch_archive(original)
        for filename in ('message_1.db', 'biz_message_0.db'):
            for mode in ('init', 'missing', 'empty', 'mapping'):
                with self.subTest(filename=filename, mode=mode):
                    job, lib = inspect(filename + mode, filename, mode)
                    self.assertEqual(job.get('error_code'), 'partial_snapshot')
                    self.assertEqual(self.service.library, original)
                    self.assertEqual(lib['excluded_shards'], [str(Path('message')/filename)])
                    self.assertEqual(lib['used_shards'], original['used_shards'])
                    reason = 'missing' if mode == 'missing' else 'previously_used'
                    self.assertEqual(job['diagnostic'][reason + '_shards'], 1)

    def test_unused_mapping_can_vanish_without_reopening_previous_snapshot(self):
        sources = ['message/message_0.db', 'message/message_1.db']
        self.bad.unlink()
        with closing(sqlite3.connect(self.bad)) as db, db:
            db.execute('CREATE TABLE Name2Id (user_name TEXT)')
        job = self.service._new_job('connect', 'synthetic')
        self.service._inspect_snapshot(job, self.lib, lambda: None, sources)
        self.assertEqual(self.lib['used_shards'], [str(Path(sources[0]))])
        self.service._update(job, status='completed')
        self.service._switch_archive(self.lib)
        current = fixture(self.root/'clean', count=12)
        current['account_dir'] = self.lib['account_dir']
        (Path(current['root'])/sources[1]).unlink()
        with patch('wx4.reader.Wx4Data.verified_empty_files',
                          side_effect=AssertionError('do not rescan the old snapshot')):
            job = self.service._new_job('connect', 'synthetic')
            self.service._inspect_snapshot(job, current, lambda: None, sources[:1])
        self.assertNotIn('excluded_shards', current)

    def test_previous_mapping_only_is_not_mistaken_for_lost_chat_rows(self):
        self.service.library.update(account_dir=self.lib['account_dir'])
        with closing(sqlite3.connect(self.previous/'message'/'message_1.db')) as db, db:
            table = db.execute("SELECT name FROM sqlite_master WHERE name LIKE 'Msg_%'").fetchone()[0]
            db.execute(f'DROP TABLE "{table}"')
        self.bad.unlink()
        with closing(sqlite3.connect(self.bad)) as db, db:
            db.execute('CREATE TABLE TimeStamp (id INTEGER)')
        job = self.service._new_job('connect', 'synthetic')
        sources = ['message/message_0.db','message/message_1.db']
        rows = self.service._inspect_snapshot(job, self.lib, lambda:None, sources)
        self.assertEqual(len(rows), 1)
        self.assertNotIn('excluded_shards', self.lib)

    def test_listed_shard_still_blocks_unreadable_or_unverified_databases(self):
        self.bad.unlink()
        with closing(sqlite3.connect(self.bad)) as db, db:
            db.executescript('CREATE TABLE TimeStamp (id INTEGER); INSERT INTO TimeStamp VALUES(1);')
            page = db.execute("SELECT rootpage FROM sqlite_master WHERE name='TimeStamp'").fetchone()[0]
            size = db.execute('PRAGMA page_size').fetchone()[0]
        original = self.lib.copy()
        sources = ['message/message_0.db','message/message_1.db']
        def inspect_failure(expected, code):
            lib = original.copy()
            job = self.service._new_job('connect', 'synthetic')
            self.service._run(job, lambda:self.service._inspect_snapshot(job,lib,lambda:None,expected))
            self.assertEqual(job['status'], 'failed')
            self.assertEqual(job['diagnostic'][code + '_shards'], 1)
            self.assertEqual(self.service.library['root'], str(self.previous))
        inspect_failure(sources[:1], 'metadata_only')
        self.service.library.update(account_dir=self.lib['account_dir'])
        inspect_failure(sources, 'previously_used')
        with self.bad.open('r+b') as stream:
            stream.seek((page-1)*size)
            stream.write(bytes(size))
        inspect_failure(sources, 'table_read')

    def test_previous_nonempty_shard_is_not_replaced_by_a_blank_one(self):
        self.service.library.update(account_dir=self.lib['account_dir'])
        from wx4.reader import Wx4Data
        with closing(sqlite3.connect(self.bad.with_name('message_0.db'))) as db, db:
            db.execute('CREATE TABLE TimeStamp (id INTEGER)')
            db.execute(f'CREATE TABLE "{Wx4Data.msg_table_for("empty")}" AS SELECT * FROM "{Wx4Data.msg_table_for(SESSION)}" WHERE 0')
        with closing(sqlite3.connect(Path(self.lib['root'])/'session'/'session.db')) as db, db:
            db.execute("INSERT INTO SessionTable (username) VALUES ('empty')")
        self.bad.unlink()
        with closing(sqlite3.connect(self.bad)) as db, db:
            db.execute('CREATE TABLE TimeStamp (id INTEGER)')
        job = self.inspect()
        self.assertEqual(job['diagnostic']['metadata_only_shards'], 1)
        self.assertIn('初始化表', job['detail'])
        self.assertIn('查看 1 个会话', job['detail'])
        self.assertIn('仅打开可用部分', self.service.public_task(job)['detail'])
        self.service.open_partial(job['id'])
        with self.service.read_archive() as archive:
            self.assertEqual(archive.message_count(SESSION, {}), 6)
        history = self.service.public_task(job)
        self.assertNotIn('仅打开可用部分', history['detail'])
        self.assertNotIn('can_open_partial', history)
        self.assertIn('历史任务', history['detail'])

    def test_old_task_does_not_offer_expired_partial_action(self):
        original = 'message_1.db 含无法识别的消息表。共 1 个数据库异常，已保留原归档。'
        detail = original + '可在任务页仅打开其余 60 个可用会话，部分记录会缺失。'
        job = self.service._new_job('connect', 'synthetic', status='failed',
                                    error_code='partial_snapshot', detail=detail)
        item = self.service.public_task(job)
        self.assertTrue(item['detail'].startswith(original))
        self.assertNotIn('可在任务页', item['detail'])
        self.assertNotIn('can_open_partial', item)
        self.assertEqual(job['detail'], detail)

    def test_schema_diagnostic_distinguishes_empty_unknown_and_bad_columns(self):
        source = self.lib.copy()
        for code, sql in (
            ('no_tables', 'PRAGMA user_version=1'),
            ('unknown_tables', 'CREATE TABLE secret_name(id)'),
            ('missing_local_id', 'CREATE TABLE Msg_' + 'a'*32 + '(secret_name TEXT)'),
            ('missing_create_time', 'CREATE TABLE Msg_' + 'a'*32 + '(local_id, secret_name)'),
            ('missing_content', 'CREATE TABLE Msg_' + 'a'*32 + '(local_id, create_time, secret_name)'),
        ):
            with self.subTest(code=code):
                # Each connection attempt constructs a new library without prior exclusions.
                self.lib = source.copy()
                self.bad.unlink()
                with closing(sqlite3.connect(self.bad)) as db, db:
                    db.execute(sql)
                job = self.inspect()
                report = Path(write_report(self.service, self.root, job['id'])['path']).read_text('utf-8')
                counts = json.loads(report)['tasks'][0]['diagnostic']
                self.assertEqual(counts[code + '_shards'], 1)
                self.assertEqual(counts['schema_shards'], 1)
                for word in ('message_1.db', 'secret_name', 'a'*32, str(self.root)):
                    self.assertNotIn(word, report)

    def test_good_snapshot_needs_no_approval(self):
        job = self.service._new_job('connect', 'synthetic')
        self.assertEqual(len(self.service._inspect_snapshot(job, self.lib, lambda: None)), 1)
        self.assertNotIn('excluded_shards', self.lib)
        with closing(Archive(self.lib)) as archive:
            self.assertEqual(archive.message_count(SESSION, {}), 12)
