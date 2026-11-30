import copy, hashlib, time, unittest
from unittest.mock import patch
from marketing_engine import ga4_owner_acceptance as a
from marketing_engine.core import Blocked, canonical, sha
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

class AcceptanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sk=Ed25519PrivateKey.generate()
        cls.pk=cls.sk.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw)

    def test_signature_and_pinned_key(self):
        payload={"schema_version":1,"issued_at":100,"expires_at":200}
        sig=self.sk.sign(a.DOMAIN+canonical(payload)).hex()
        env={"schema_version":1,"payload":payload,"signature":sig}
        with patch.object(a,"OWNER_ACCEPTANCE_PUBLIC_KEY",self.pk):
            self.assertEqual(a.verify_envelope(env),payload)
            bad=copy.deepcopy(env); bad["payload"]["expires_at"]=201
            with self.assertRaisesRegex(Blocked,"SIGNATURE_INVALID"): a.verify_envelope(bad)
        with patch.object(a,"OWNER_ACCEPTANCE_PUBLIC_KEY",None):
            with self.assertRaisesRegex(Blocked,"NOT_PROVISIONED"): a.verify_envelope(env)

    def test_observation_must_match_and_be_fresh(self):
        now=int(time.time())
        record={"schema_version":1,"record_type":"OWNER_OBSERVED_GA4_PROPERTY_READ_ROLE",
                "observed_at":now,"source_artifact_sha256":"a"*64,
                "claims":{"property_id":"565551223","role":"viewer","read_access_verified":True}}
        a.check_observation(record,record["record_type"],record["claims"],now)
        bad=dict(record,claims=dict(record["claims"],read_access_verified=False))
        with self.assertRaisesRegex(Blocked,"OBSERVATION_INVALID"):
            a.check_observation(bad,record["record_type"],record["claims"],now)
        stale=dict(record,observed_at=now-a.MAX_OBSERVATION_AGE-1)
        with self.assertRaisesRegex(Blocked,"OBSERVATION_INVALID"):
            a.check_observation(stale,record["record_type"],record["claims"],now)

    def test_expired_acceptance_blocks(self):
        now=int(time.time())
        with self.assertRaisesRegex(Blocked,"EXPIRED"):
            a.verify_documents("unused",{"issued_at":now-2000,"expires_at":now-1},{},now=now)

if __name__=="__main__": unittest.main()
