"""Exact native release identities and lossless channel runtime contract."""
import copy
import hashlib
import json
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import yaml
from test_pool_retention_release import previous_model
from test_recovery_release import CURRENT_APPS as APPS

ROOT = Path(__file__).resolve().parents[1]
NAME = 'willitmod-dev-5tratsmack'
RECORD = json.loads((ROOT / 'SMACK-RELEASE-2026-10-01.json').read_text())

def validate_model(current):
    restored = previous_model(NAME,current)
    allowed = {('services', 'app', 'image'), ('services', 'app', 'healthcheck', 'test')}
    allowed.update(('services', 'app', 'environment', key) for key in
                   ('APP_IMAGE', 'APP_VERSION', 'APP_REVISION', 'FIVETRAT_RELEASE_TAG'))
    if RECORD['channel'] == 'main':
        allowed.update({('services', 'swap', 'image'), ('services', 'app', 'stop_signal'),
                        ('services', 'app', 'hostname')})
    assert {tuple(row['path']) for row in RECORD['approvedRuntimeChanges']} == allowed
    for row in RECORD['approvedRuntimeChanges']:
        node = restored
        for key in row['path'][:-1]:
            node = node[key]
        assert node[row['path'][-1]] == row['after']
        if row['existed']:
            node[row['path'][-1]] = row['before']
        else:
            del node[row['path'][-1]]
    sha = hashlib.sha256(json.dumps(restored, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    assert sha == RECORD['baselineComposeSha256'], 'unapproved runtime change'
    return restored

class SmackReleaseTests(unittest.TestCase):
    def test_exact_images_version_source_and_manifests(self):
        result = subprocess.run([sys.executable, str(ROOT / 'scripts/validate-5tratsmack-metadata.py')],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(RECORD['version'], '0.11.18')
        self.assertEqual(RECORD['sourceRevision'], 'fa08d11623b51159f78c47ac2e2a93cab639cb71')
        self.assertEqual(RECORD['platforms'], ['linux/amd64', 'linux/arm64'])

    def test_all_other_runtime_fields_are_exact_channel_baseline(self):
        current = yaml.safe_load((ROOT / NAME / 'docker-compose.yml').read_text())
        validate_model(current)
        for service, field, value in [
            ('node-a', 'image', 'different-core'), ('ckpool', 'image', 'different-pool'),
            ('app', 'volumes', ['/different:/data']), ('app', 'ports', ['1234:3000']),
            ('swap', 'volumes', ['/different-wallet:/data']),
            ('node-a', 'stop_signal', 'SIGINT'), ('app', 'healthcheck', {'test': ['CMD', 'true']}),
            ('app', 'environment', {'APP_CHANNEL': 'wrong'})]:
            with self.subTest(service=service, field=field):
                changed = copy.deepcopy(current)
                changed['services'][service][field] = value
                with self.assertRaises((AssertionError, KeyError)):
                    validate_model(changed)

    def test_metadata_rejects_stale_version_source_broker_or_python_healthcheck(self):
        with tempfile.TemporaryDirectory(prefix='smack-store-metadata-') as raw:
            root = Path(raw)
            (root / 'scripts').mkdir()
            shutil.copytree(ROOT / NAME, root / NAME)
            for name in ['scripts/validate-5tratsmack-metadata.py', 'README.md',
                         'SMACK-RELEASE-2026-10-01.json', 'SMACK-PUBLISHED-IMAGES-2026-10-01.json',
                         'POOL-RETENTION-2026-10-01.json', 'RECOVERY-2026-10-02.json', 'SMACK-ALERTS-2026-10-02.json', 'SMACK-HERO-2026-10-15.json',
                         'APP-VERSION-NORMALIZATION-2026-10-15.json', 'SMACK-STORE-UPDATE-2026-10-15.json',
                         'scripts/smack_store_release.py', 'SMACK-WORKER-FLEET-2026-11-30.json', 'release-records/smack-0.11.24-protected-image.json', 'release-records/smack-0.11.23-store-image.json',
                         'release-records/smack-0.11.23-platform-delivery.json', 'tests/test_smack_platform_delivery.py']:
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_bytes((ROOT / name).read_bytes())
            clean = subprocess.run([sys.executable, str(root / 'scripts/validate-5tratsmack-metadata.py')],
                                   capture_output=True, text=True, timeout=10)
            self.assertEqual(clean.returncode, 0, clean.stderr)
            original = (ROOT / NAME / 'docker-compose.yml').read_text()
            actual = yaml.safe_load(original)['services']['app']
            for before, after in [
                ('      APP_VERSION: '+json.dumps(actual['environment']['APP_VERSION']), '      APP_VERSION: 0.11.18'),
                (actual['environment']['APP_REVISION'], '0' * 40),
                (RECORD['kdfImageRef'], RECORD['kdfImageRef'].replace('@sha256:', '@sha256:0')),
                ('    stop_signal: SIGINT', '    stop_signal: SIGTERM'),
                ('"CMD", "curl"', '"CMD", "python3"'),
                (actual['image'], actual['image'].replace('@sha256:', '@sha256:0'))]:
                with self.subTest(before=before):
                    self.assertIn(before, original, 'tamper fixture must mutate the current recipe')
                    (root / NAME / 'docker-compose.yml').write_text(original.replace(before, after))
                    result = subprocess.run([sys.executable, str(root / 'scripts/validate-5tratsmack-metadata.py')],
                                            capture_output=True, text=True, timeout=10)
                    self.assertNotEqual(result.returncode, 0)

    def test_provenance_is_public_and_has_no_host_configuration(self):
        data = (ROOT / 'SMACK-PUBLISHED-IMAGES-2026-10-01.json').read_text()
        for private in ('/Users/', '/home/forge', '10.10.10.', 'PAYOUT_ADDRESS', 'APP_PASSWORD'):
            self.assertNotIn(private, data)
        evidence = json.loads(data)
        self.assertEqual(set(evidence['images']), {'amd64', 'arm64'})
        self.assertEqual(evidence['images']['amd64']['configDigest'],
                         'sha256:d58680f81abd75ed5591395c156674ab111f4d68f1281de4dc9e1d7328fe710d')
        self.assertEqual(evidence['images']['arm64']['configDigest'],
                         'sha256:ceb13072ad877f7f57149d86d3bcf67ab8d6d14ce77bd408fe2032690d2661fb')

if __name__ == '__main__':
    unittest.main()
