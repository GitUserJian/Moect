"""Forwarded attachments cached under their original conversation."""
import io
import json
import sqlite3
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image

from core.data import Archive
from core.resources import BatchMediaIndex, ResourceStore
from tests import test_incremental_forward as forwards, test_media_updates as media
from tests.test_core import SESSION
from wx4 import WECHAT_TIME_ZONE
from wx4.forward import record_directory


class ForwardResourceTests(unittest.TestCase):
    setUp = forwards.ForwardRepairTests.setUp
    run_job = forwards.ForwardRepairTests.run_job
    export = forwards.ForwardRepairTests.export
    add = forwards.ForwardRepairTests.add
    add_forward = forwards.ForwardRepairTests.add_forward
    read = forwards.ForwardRepairTests.read
    preview = forwards.ForwardRepairTests.preview
    start = forwards.ForwardRepairTests.start

    def test_record_directory_reads_only_the_expected_protobuf_field(self):
        token = b'0123456789abcdef'
        self.assertEqual(record_directory(b'\x08\x01\x4a\x12\x0a\x10'+token), token.decode())
        for malformed in (None, b'', b'\x0a\x10'+token, b'\x4a\x12\x0a\x10'+token[:-1],
                          b'\x4a\x12\x0a\x10'+b'../private/path!', b'\x80'*20,
                          b'\x4a\x12\x0a\x10'+token+b'\x00'):
            self.assertEqual(record_directory(malformed), '')

    def cached_record(self):
        directory = '0123456789abcdef'
        filename = 'shared.pdf'
        file = '<dataitem datatype="8"><datatitle>'+filename+'</datatitle></dataitem>'
        inside = forwards.image('7') + file
        self.add_forward('<dataitem datatype="17"><recorditem>'+escape(forwards.record(inside))
                         +'</recorditem></dataitem>'+file)
        with closing(sqlite3.connect(self.source)) as db, db:
            # PackedInfoData field 9 / field 1 is this forward's cache directory.
            packed = b'\x08\x01\x4a\x12\x0a\x10'+directory.encode()
            db.execute(f'UPDATE "{self.table}" SET packed_info_data=? WHERE local_id=16', (packed,))
        month = datetime.fromtimestamp(1800000015, WECHAT_TIME_ZONE).strftime('%Y-%m')
        folder = self.images.parents[1]/month/'Rec'/directory
        (folder/'Img').mkdir(parents=True)
        (folder/'Img/0_0').write_bytes(media.png(24))
        (folder/'Img/0_0_t').write_bytes(media.png(8))
        for index, content in (('0_1', b'%PDF nested'), ('1', b'%PDF outer')):
            target = folder/'F'/index/filename
            target.parent.mkdir(parents=True)
            target.write_bytes(content)
        return folder

    def test_positional_record_cache_exports_nested_images_and_same_named_files(self):
        self.cached_record()
        for fmt in ('html', 'json', 'jsonl'):
            with self.subTest(format=fmt):
                job = self.export(format=fmt, includeAvatars=False)
                entry = self.service.task_file(job['id'])
                if fmt == 'html':
                    card = media.archive_rows(entry)[-1]['forward']
                    page = entry.parent/card['html']
                    outer = media.archive_rows(page)
                    inner = media.archive_rows(page.parent/outer[0]['forward']['html'])
                    sidecar = json.loads((entry.parent/card['json']).read_text('utf8'))['messages']
                    self.assertEqual(inner[0]['resources'], sidecar[0]['forward']['messages'][0]['resources'])
                else:
                    outer = self.read(entry)[1][-1]['forward']['messages']
                    inner = outer[0]['forward']['messages']
                for row in (*inner, outer[1]):
                    self.assertNotIn('resource_status', row)
                    self.assertNotIn('_forward_cache', row)
                    self.assertEqual(row['resources'][0]['status'], 'available')
                with Image.open(entry.parent/inner[0]['resources'][0]['path']) as image:
                    self.assertEqual(image.size, (24, 24))
                self.assertEqual((entry.parent/inner[1]['resources'][0]['path']).read_bytes(), b'%PDF nested')
                self.assertEqual((entry.parent/outer[1]['resources'][0]['path']).read_bytes(), b'%PDF outer')

    def test_positional_cache_does_not_borrow_another_record_or_follow_path_traversal(self):
        folder = self.cached_record()
        with closing(Archive(self.library)) as archive, closing(ResourceStore(
                archive.data, SESSION, self.out)) as store:
            parent = next(m for m in archive.messages(SESSION) if m['local_id']==16)
            child = store.forward_record(parent)['messages'][0]['forward']['messages'][0]
            self.assertEqual(store._candidates(child), [folder/'Img/0_0', folder/'Img/0_0_t'])
            unrelated = dict(child, _forward_cache=dict(child['_forward_cache'], directory='f'*16))
            self.assertEqual(store._candidates(unrelated), [])
            for field, value in (('directory','../0123456789abcdef'), ('month','../../2027-01'), ('index','../../0_0')):
                bad = dict(child, _forward_cache=dict(child['_forward_cache'], **{field:value}))
                self.assertEqual(store._candidates(bad), [])
            document = store.forward_record(parent)['messages'][1]
            self.assertEqual(store._candidates(document), [folder/'F/1/shared.pdf'])
            bad = dict(document, extra={'filename':'../../shared.pdf'})
            self.assertEqual(store._candidates(bad), [])

    def test_downloaded_positional_resources_repair_existing_forward_pages(self):
        folder = self.cached_record()
        image, document = folder/'Img/0_0', folder/'F/0_1/shared.pdf'
        image.unlink();document.unlink()
        job = self.export(includeAvatars=False)
        image.write_bytes(media.png(24));document.write_bytes(b'%PDF nested')
        preview = self.preview(job)
        self.assertEqual(preview['repaired'], 2)
        updated = self.start(preview)
        self.assertEqual(updated['status'], 'completed', updated['detail'])
        entry = self.service.task_file(updated['id'])
        card = media.archive_rows(entry)[-1]['forward']
        page = entry.parent/card['html']
        outer = media.archive_rows(page)
        inner = media.archive_rows(page.parent/outer[0]['forward']['html'])
        for row in inner:
            self.assertNotIn('resource_status', row)
            self.assertTrue((page.parent/row['resources'][0]['path']).is_file())

    def test_nested_images_and_documents_from_original_chat_are_portable(self):
        folder = self.account/'msg/attach/original-chat/2026-10'
        folder.mkdir(parents=True)
        image = io.BytesIO()
        Image.new('RGB', (12, 12), 'blue').save(image, 'BMP')
        (folder/('1'*32+'.bmp')).write_bytes(image.getvalue())
        document = b'%PDF-1.4 forwarded document'
        (folder/('2'*32+'.pdf')).write_bytes(document)
        body = (forwards.image('1') + '<dataitem datatype="8"><datatitle>报告.pdf</datatitle>'
                '<fullmd5>'+'2'*32+'</fullmd5></dataitem>')
        self.add_forward('<dataitem datatype="17"><recorditem>' + escape(forwards.record(body))
                         + '</recorditem></dataitem>')
        for fmt in ('html', 'json', 'jsonl'):
            with self.subTest(format=fmt):
                job = self.export(format=fmt, includeAvatars=False)
                self.assertEqual(job['status'], 'completed', job['detail'])
                entry = self.service.task_file(job['id'])
                if fmt == 'html':
                    card = media.archive_rows(entry)[-1]['forward']
                    sidecar = json.loads((entry.parent/card['json']).read_text('utf8'))
                    rows = sidecar['messages'][0]['forward']['messages']
                    page = entry.parent/card['html']
                    nested = media.archive_rows(page)[0]['forward']
                    rendered = media.archive_rows(page.parent/nested['html'])
                    self.assertEqual([r['resources'] for r in rendered], [r['resources'] for r in rows])
                else:
                    rows = self.read(entry)[1][-1]['forward']['messages'][0]['forward']['messages']
                for row in rows:
                    self.assertNotIn('resource_status', row)
                    resource, = row['resources']
                    self.assertEqual(resource['status'], 'available')
                    self.assertTrue((entry.parent/resource['path']).is_file())
                self.assertEqual((entry.parent/rows[1]['resources'][0]['path']).read_bytes(), document)
                self.assertEqual(rows[1]['resources'][0]['name'], '报告.pdf')
                with Image.open(entry.parent/rows[0]['resources'][0]['path']) as exported:
                    self.assertEqual(exported.size, (12, 12))
                    self.assertEqual(exported.convert('RGB').getpixel((0, 0)), (0, 0, 255))

    def test_shared_index_resolves_documents_by_digest_and_keeps_names_scoped(self):
        folder = self.account/'msg/attach/original-chat'
        folder.mkdir(parents=True)
        digest = '2'*32
        hashed = folder/(digest+'.docx')
        hashed.write_bytes(b'synthetic document')
        (folder/'private.docx').write_bytes(b'unrelated file')
        shared = BatchMediaIndex(self.out)
        for session in (SESSION, 'another-chat'):
            with self.subTest(session=session), closing(Archive(self.library)) as archive, closing(
                    ResourceStore(archive.data, session, self.out, batch_media=shared)) as store:
                store._index_forward_media()
                self.assertEqual(store._candidates({'kind':'file', '_media':{'hashes':[digest]},
                                                    'extra':{'filename':'forwarded.docx'}}), [hashed])
                self.assertEqual(store._candidates({'kind':'file', 'extra':{'filename':'private.docx'}}), [])


if __name__ == '__main__':
    unittest.main()
