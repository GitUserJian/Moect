"""Forwarded attachments cached under their original conversation."""
import io
import json
import unittest
from contextlib import closing
from xml.sax.saxutils import escape

from PIL import Image

from core.data import Archive
from core.resources import BatchMediaIndex, ResourceStore
from tests import test_incremental_forward as forwards, test_media_updates as media
from tests.test_core import SESSION


class ForwardResourceTests(unittest.TestCase):
    setUp = forwards.ForwardRepairTests.setUp
    run_job = forwards.ForwardRepairTests.run_job
    export = forwards.ForwardRepairTests.export
    add = forwards.ForwardRepairTests.add
    add_forward = forwards.ForwardRepairTests.add_forward
    read = forwards.ForwardRepairTests.read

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
