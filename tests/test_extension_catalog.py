"""Release, load and upgrade a never-bundled declarative extension."""
import json
import threading
import unittest
from unittest.mock import patch

from core import plugin_catalog as catalog
from core.plugins import CATALOG
from tests import test_community_plugins as fixture

KEY = fixture.KEY


class Extensions(unittest.TestCase):
    setUp = fixture.CommunityTests.setUp
    for name in ('put','get','read_catalog','fetch','publish','wait','act','refresh','restart_offline'):
        locals()[name] = getattr(fixture.CommunityTests, name)

    def build(self, number='1.0.0', kind='assistant', **extra):
        item = dict(id=KEY, name='校对助手', type=kind, version=number, description='检查聊天中的笔误')
        recipe = dict(instructions='仅校对', tasks=[['校对', '标出笔误']], **extra)
        with patch.object(fixture.publisher.urllib.request, 'build_opener') as opener:
            opener.return_value.open.side_effect = [fixture.Response(json.dumps(item).encode()),
                                                   fixture.Response(b'MIT'),fixture.Response(json.dumps(recipe).encode())]
            return fixture.publisher.build_package('demo/proofreader','a'*40,KEY,number,self.root)

    def test_public_recipe_lifecycle(self):
        self.publish(package=self.build())
        self.assertEqual('assistant', self.refresh()['type'])
        self.assertFalse(self.svc.plugins.access.active)
        self.assertTrue(self.act('install')['enabled'])
        self.assertEqual(['校对'],self.svc.call('plus_options', {'id':KEY})['tasks'])
        self.publish(package=self.build('1.0.1'))
        self.assertEqual('1.0.1', self.refresh()['updateVersion'])
        self.assertEqual('1.0.1', self.act('update',version='1.0.1')['version'])
        self.publish(withdraw=KEY)
        self.assertTrue(self.refresh()['unlisted'])
        self.restart_offline()
        self.assertEqual('仅校对', self.svc.plugins.recipe(KEY)['instructions'])
        self.assertTrue(self.wait()['enabled'])
        self.assertIsNone(self.act('uninstall'))

    def test_interrupted_upgrade_recovers_old_version_and_disabled_state(self):
        self.publish(package=self.build())
        self.refresh()
        self.assertTrue(self.act('install')['enabled'])
        self.act('toggle',enabled=False)
        root = self.svc.plugins.root
        old = root/('.rollback-'+KEY)
        (root/KEY).rename(old)
        self.restart_offline()
        item = self.wait()
        self.assertTrue(item['installed'])
        self.assertFalse(item['enabled'])
        self.assertFalse(old.exists())
        self.assertEqual('1.0.0',item['version'])

    def test_import_requires_approved_receipt(self):
        file,entry = self.build(kind='knowledge')
        with self.assertRaises(ValueError):
            self.svc.plugins.import_path(file)
        self.publish(package=(file,entry))
        self.refresh()
        self.svc.plugins.import_path(file)
        self.assertTrue(self.wait()['enabled'])
        (self.svc.plugins.root/KEY/'content.json').write_bytes(b'{}')
        with self.assertRaises(ValueError):
            self.svc.plugins.recipe(KEY)

    def test_publisher_limits_and_identity(self):
        for kind in ('media','reply','voice','script'):
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                self.build(kind=kind)
        with self.assertRaises(ValueError):
            self.build(script='unapproved')
        self.publish(package=self.build())
        with self.assertRaises(ValueError):
            self.publish(package=self.build('1.0.1','knowledge'))
        entries=self.read_catalog(self,self.public)['plugins']
        encoded=catalog.encode_catalog(entries,17)
        self.assertEqual({},encoded['plugins'])
        self.assertEqual(entries,encoded['extensions'])
        encoded['plugins'][KEY] = entries[KEY]
        with patch.object(catalog,'signed_payload',return_value=encoded),self.assertRaises(ValueError):
            catalog.parse_catalog(b'{}',self.public)

    def test_checks_join_and_continue_independently(self):
        manager=self.svc.plugins
        slow=threading.Event()
        release=threading.Event()
        paid=threading.Event()
        def delayed():
            slow.set()
            return release.wait(3)
        with patch.object(manager,'_refresh_catalog',side_effect=delayed) as public, \
             patch.object(manager,'_refresh_plus',side_effect=lambda:paid.set() or True) as private, \
             patch.object(manager,'_latest',return_value=None) as voice:
            try:
                manager.check_all()
                self.assertTrue(slow.wait(2))
                self.assertTrue(paid.wait(2))
                manager.check(KEY)
                manager.check(KEY)
            finally:
                release.set()
            self.wait()
            self.assertEqual(1,public.call_count)
            self.assertEqual(1,private.call_count)
            self.assertEqual(len(CATALOG),voice.call_count)
