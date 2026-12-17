import base64, importlib, os, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import release_verify as rv

class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.p=Path(self.tmp.name)
        self.key=Ed25519PrivateKey.generate()
        self.pub=self.key.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw)
        self.base=self.p/"nightscanners.py"
        self.state=self.p/".desktop-updates";self.state.mkdir()
        self.old=self.make("0.1.1-alpha")
        self.new=self.make("0.1.2-alpha")
        self.latest=self.make("0.1.3-alpha")
        self.base.write_bytes(self.old[1])
        (self.p/"desktop-baseline.json").write_bytes(self.old[0])
        (self.p/"desktop-release.pub").write_bytes(self.pub)
        # Load the launcher with a fixture installation directory rather than a real station.
        import types
        self.l=types.ModuleType("launcher_fixture")
        script=Path(__file__).with_name("launcher.py")
        self.l.__file__=str(self.p/"launcher.py")
        exec(compile(script.read_bytes(),str(script),"exec"),self.l.__dict__)
        self.marker=self.p/"station-identity-fixture"
        self.marker.write_bytes(b"preserve this")
        self.addCleanup(lambda:self.assertEqual(self.marker.read_bytes(),b"preserve this"))

    def make(self,v,change=None):
        source=("VERSION = '"+v.replace("-alpha","-desktop-alpha")+"'\n").encode()
        rel={"format":1,"channel":"nightscanners-desktop-alpha","version":v,
             "file":"nightscanners-desktop-client-"+v+".py","bytes":len(source),"sha256":rv.sha(source)}
        if change:rel.update(change)
        signature=base64.b64encode(self.key.sign(rv.canonical(rel))).decode()
        return rv.canonical({"release":rel,"signature":signature}),source

    def network(self,release):
        raw,source=release
        def fetch(name,limit):
            if name==rv.MANIFEST:return raw
            if name==rv.verify(raw,self.pub)["file"]:return source
            raise AssertionError(name)
        return fetch

    def test_signature_and_payload(self):
        r=rv.verify(self.new[0],self.pub)
        self.assertEqual(rv.check_source(r,self.new[1]),self.new[1])
        with self.assertRaises(Exception):rv.check_source(r,self.new[1]+b"x")
        with self.assertRaises(Exception):rv.verify(self.new[0],os.urandom(32))
        bad,_=self.make("0.1.2-alpha",{"file":"../../unexpected.py"})
        with self.assertRaises(Exception):rv.verify(bad,self.pub)
        bad,_=self.make("0.1.2-alpha",{"channel":"other"})
        with self.assertRaises(Exception):rv.verify(bad,self.pub)

    def test_offline_and_optout(self):
        with patch.object(rv,"fetch",side_effect=OSError("offline")),patch.object(self.l,"run_client",return_value=0) as run:
            self.assertEqual(self.l.launch(),0)
            self.assertEqual(run.call_args.args[0][0]["version"],"0.1.1-alpha")
        self.l.DISABLE.touch()
        with patch.object(rv,"fetch") as fetch,patch.object(self.l,"run_client",return_value=0):
            self.assertEqual(self.l.launch(),0)
            fetch.assert_not_called()

    def test_good_update_and_no_downgrade(self):
        with patch.object(rv,"fetch",side_effect=self.network(self.new)),patch.object(self.l,"run_client",return_value=0) as run:
            self.assertEqual(self.l.launch(),0)
            self.assertEqual(run.call_args.args[0][0]["version"],"0.1.2-alpha")
        self.assertEqual(self.l.good()[0]["version"],"0.1.2-alpha")
        with patch.object(rv,"fetch",side_effect=self.network(self.old)),patch.object(self.l,"run_client",return_value=0) as run:
            self.assertEqual(self.l.launch(),0)
            self.assertEqual(run.call_args.args[0][0]["version"],"0.1.2-alpha")

    def test_rollback_and_newer_release(self):
        with patch.object(rv,"fetch",side_effect=self.network(self.new)),patch.object(self.l,"run_client",side_effect=[1,0]) as run:
            self.assertEqual(self.l.launch(),0)
            self.assertEqual([c.args[0][0]["version"] for c in run.call_args_list],["0.1.2-alpha","0.1.1-alpha"])
        with patch.object(rv,"fetch",side_effect=self.network(self.new)),patch.object(self.l,"run_client",return_value=0) as run:
            self.l.launch()
            self.assertEqual(run.call_args.args[0][0]["version"],"0.1.1-alpha")
        with patch.object(rv,"fetch",side_effect=self.network(self.latest)),patch.object(self.l,"run_client",return_value=0):
            self.l.launch()
        self.assertEqual(self.l.good()[0]["version"],"0.1.3-alpha")

    def test_interrupted_trial(self):
        (self.state/"trial.json").write_bytes(self.new[0])
        with patch.object(rv,"fetch",side_effect=self.network(self.new)),patch.object(self.l,"run_client",return_value=0) as run:
            self.l.launch()
            self.assertEqual(run.call_args.args[0][0]["version"],"0.1.1-alpha")
        self.assertFalse((self.state/"trial.json").exists())
        self.assertTrue((self.state/"failed.json").exists())

    def test_tampered_candidate_not_run(self):
        with patch.object(rv,"fetch",side_effect=self.network((self.new[0],b"bad"))),patch.object(self.l,"run_client",return_value=0) as run:
            self.l.launch()
            self.assertEqual(run.call_args.args[0][0]["version"],"0.1.1-alpha")

if __name__=="__main__":
    unittest.main(verbosity=2)
