"""Offline tests for `go` sites (Goravel and plain Go apps, with a database): python3 -m unittest discover -s tests"""
import importlib.machinery, importlib.util, json, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


def load(name):
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_"), str(ROOT / "server" / name))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec); loader.exec_module(mod)
    return mod


D = {"site": "naan", "type": "go", "domains": ["naan.example.com"], "port": 3107, "start": "./main", "database": "postgres",
     "hooks": [], "health_path": "/", "repo": "o/r", "packages": []}

GORAVEL_EXAMPLE = "APP_NAME=Goravel\nAPP_ENV=local\nAPP_KEY=\nAPP_DEBUG=true\nAPP_URL=http://localhost\nAPP_HOST=127.0.0.1\nAPP_PORT=3000\nDB_CONNECTION=mysql\nDB_HOST=127.0.0.1\nDB_PORT=3306\n"


class GoSites(unittest.TestCase):
    def setUp(self):
        self.s = load("lunova-site"); self.tmp = Path(tempfile.mkdtemp())
        self.s.SITES = self.tmp / "sites"; self.s.REG = self.tmp / "reg"; self.s.CADDY = self.tmp / "caddy"; self.s.UNITS = self.tmp / "units"
        for p in (self.s.SITES, self.s.REG, self.s.CADDY): p.mkdir()
        self.s.cfg = lambda: {}
        self.shared = self.s.SITES / "naan" / "shared"; self.shared.mkdir(parents=True)

    # ---- what the server renders ------------------------------------------------------------------------------------------------------
    def test_go_is_a_supported_process_type(self):
        self.assertIn("go", self.s.TYPES); self.assertIn("go", self.s.PROCESS_TYPES)

    def test_caddy_proxies_the_domain_to_the_binary(self):
        out = self.s.render_caddy("naan", D)
        self.assertIn("naan.example.com {", out); self.assertIn("reverse_proxy 127.0.0.1:3107", out); self.assertNotIn("php_fastcgi", out)

    def test_unit_runs_the_binary_and_gives_goravel_its_host_and_port(self):
        u = self.s.render_unit("naan", D)
        self.assertIn("exec ./main", u); self.assertIn("WorkingDirectory=/srv/sites/naan/current", u)
        self.assertIn("PORT=3107 HOST=127.0.0.1 APP_HOST=127.0.0.1 APP_PORT=3107", u)
        self.assertNotIn("APP_PORT", self.s.render_unit("n", {**D, "type": "node", "start": "node server.js"}))

    # ---- environment --------------------------------------------------------------------------------------------------------------------
    def test_seed_env_gives_goravel_production_defaults_and_a_32_char_key_once(self):
        rel = self.tmp / "rel"; rel.mkdir(); (rel / ".env.example").write_text(GORAVEL_EXAMPLE)
        self.s.seed_env("naan", D, rel)
        kv = self.s.parse_env((self.shared / ".env.base").read_text())
        self.assertEqual(len(kv["APP_KEY"]), 32); self.assertTrue(kv["APP_KEY"].isalnum())
        self.assertEqual((kv["APP_ENV"], kv["APP_DEBUG"], kv["APP_URL"]), ("production", "false", "https://naan.example.com"))
        first = kv["APP_KEY"]; self.s.seed_env("naan", D, rel)
        self.assertEqual(self.s.parse_env((self.shared / ".env.base").read_text())["APP_KEY"], first)   # never regenerated: it would break stored data

    def test_a_sealed_app_key_is_kept(self):
        (self.shared / ".env.base").write_text("APP_KEY=" + "k" * 32 + "\n")
        rel = self.tmp / "rel"; rel.mkdir(); self.s.seed_env("naan", D, rel)
        self.assertEqual(self.s.parse_env((self.shared / ".env.base").read_text())["APP_KEY"], "k" * 32)

    def test_env_file_uses_goravel_connection_name_and_the_servers_port(self):
        self.s.save("naan", D)
        (self.shared / ".env.base").write_text(GORAVEL_EXAMPLE)   # what a copied .env.example looks like: APP_PORT=3000, DB_CONNECTION=mysql
        (self.shared / "db.env").write_text("DB_CONNECTION=pgsql\nDB_HOST=127.0.0.1\nDB_PORT=5432\nDB_DATABASE=app_naan\nDB_USERNAME=app_naan\nDB_PASSWORD=pw\n")
        self.s.build_env("naan")
        kv = self.s.parse_env((self.shared / ".env").read_text())
        self.assertEqual(kv["DB_CONNECTION"], "postgres")                       # Laravel's "pgsql" is not a Goravel connection
        self.assertEqual((kv["DB_DATABASE"], kv["DB_PASSWORD"]), ("app_naan", "pw"))
        self.assertEqual((kv["APP_HOST"], kv["APP_PORT"], kv["PORT"]), ("127.0.0.1", "3107", "3107"))   # not the 3000 from .env.example
        self.assertEqual((self.shared / ".env").stat().st_mode & 0o777, 0o600)

    def test_mysql_and_sqlite_connection_names_pass_through_and_laravel_is_untouched(self):
        self.s.save("naan", {**D, "database": "mysql"})
        (self.shared / "db.env").write_text("DB_CONNECTION=mysql\nDB_DATABASE=app_naan\n"); self.s.build_env("naan")
        self.assertEqual(self.s.parse_env((self.shared / ".env").read_text())["DB_CONNECTION"], "mysql")
        self.s.save("naan", {**D, "type": "laravel"})
        (self.shared / "db.env").write_text("DB_CONNECTION=pgsql\nDB_DATABASE=app_naan\n"); self.s.build_env("naan")
        kv = self.s.parse_env((self.shared / ".env").read_text())
        self.assertEqual(kv["DB_CONNECTION"], "pgsql"); self.assertNotIn("APP_PORT", kv)

    # ---- register -----------------------------------------------------------------------------------------------------------------------
    def reg_args(self, **kw):
        base = dict(site="naan", type="go", domains="naan.example.com", repo=None, package=None, php=None, database=None, hook=None,
                    root=None, http_only=False, health_path="/", queue=False, scheduler=False, start=None, image=None,
                    container_port=None, host_port=None, env=None, volume=None, memory=256, tenancy_json=None, seeders_json=None, tasks_json=None)
        return NS(**{**base, **kw})

    def register(self, **kw):
        with mock.patch.object(self.s, "caddy_reload", lambda: None), mock.patch.object(self.s, "listening_ports", lambda: set()), \
             mock.patch.object(self.s, "run", lambda *a, **k: NS(returncode=0, stdout="", stderr="")), \
             mock.patch.object(self.s, "ensure_db", lambda site, engine: (self.shared / "db.env").write_text("DB_CONNECTION=pgsql\n")):
            self.s.cmd_register(self.reg_args(**kw))
        return json.loads(self.s.reg_path("naan").read_text())

    def test_register_defaults_start_to_the_built_binary_and_allocates_a_port(self):
        reg = self.register()
        self.assertEqual((reg["type"], reg["start"]), ("go", "./main")); self.assertIn(reg["port"], self.s.PORTS)
        self.assertTrue((self.s.CADDY / "naan.caddy").exists()); self.assertTrue((self.s.UNITS / "site-naan.service").exists())
        self.assertIn(f"APP_PORT={reg['port']}", (self.s.UNITS / "site-naan.service").read_text())

    def test_register_keeps_an_explicit_start_and_the_port_on_redeploy(self):
        a = self.register(start="./bin/server --addr :$PORT"); b = self.register()
        self.assertEqual(b["start"], "./bin/server --addr :$PORT"); self.assertEqual(a["port"], b["port"])

    def test_register_with_database_runs_goravel_migrations_by_default_without_it_runs_nothing(self):
        self.assertEqual(self.register(database="postgres")["hooks"], [self.s.GO_MIGRATE_HOOK])
        self.assertEqual(self.register()["hooks"], [])
        self.assertEqual(self.register(database="postgres", hook=["true"])["hooks"], ["true"])     # an explicit list wins (`hooks: []` sends ["true"])

    def test_node_and_python_still_require_a_start_command(self):
        for t in ("node", "python"):
            with self.assertRaises(SystemExit): self.s.cmd_register(self.reg_args(type=t))

    def test_go_takes_no_queue_or_scheduler(self):
        with self.assertRaises(SystemExit): self.s.cmd_register(self.reg_args(queue=True))

    # ---- release ------------------------------------------------------------------------------------------------------------------------
    def release(self, files, health=(200, "u"), hooks=None):
        d = {**D, "hooks": hooks if hooks is not None else []}
        self.s.save("naan", d)
        rel = self.s.SITES / "naan" / "releases" / "r1"; rel.mkdir(parents=True)
        for name, text in files.items():
            (rel / name).parent.mkdir(parents=True, exist_ok=True); (rel / name).write_text(text)
        with mock.patch.object(self.s, "provision", lambda pk: None), mock.patch.object(self.s, "restart", lambda *a: None), \
             mock.patch.object(self.s, "health", lambda *a: health):
            try: self.s.cmd_release(NS(site="naan", id="r1"))
            except SystemExit as e: return rel, e.code
        return rel, 0

    def test_release_links_env_and_keeps_goravel_storage_outside_the_release(self):
        rel, code = self.release({"main": "bin", "artisan": "#!/bin/sh", ".env.example": GORAVEL_EXAMPLE, "storage/logs/.gitignore": "*"})
        self.assertEqual(code, 0)
        self.assertEqual((rel / ".env").resolve(), (self.shared / ".env").resolve())
        self.assertTrue((rel / "storage").is_symlink()); self.assertEqual((rel / "storage").resolve(), (self.shared / "storage").resolve())
        self.assertTrue((self.shared / "storage" / "logs").is_dir()); self.assertTrue((self.shared / "storage" / "app").is_dir())
        self.assertTrue((rel / ".lunova-ok").exists()); self.assertEqual((self.s.SITES / "naan" / "current").resolve(), rel.resolve())

    def test_a_plain_go_app_keeps_its_own_storage_directory(self):
        rel, code = self.release({"main": "bin", "storage/store.go": "package storage"})          # no artisan file: not Goravel
        self.assertEqual(code, 0); self.assertFalse((rel / "storage").is_symlink())
        rel2 = self.s.SITES / "naan" / "releases" / "r2"; rel2.mkdir(); (rel2 / "artisan").write_text("x"); (rel2 / "storage").mkdir(); (rel2 / "storage" / "x.go").write_text("p")
        with mock.patch.object(self.s, "provision", lambda pk: None), mock.patch.object(self.s, "restart", lambda *a: None), mock.patch.object(self.s, "health", lambda *a: (200, "u")):
            self.s.cmd_release(NS(site="naan", id="r2"))
        self.assertFalse((rel2 / "storage").is_symlink())                                           # Goravel-style file but storage/ holds Go code

    def test_hooks_run_inside_the_release_with_the_env_file_in_place(self):
        rel, code = self.release({"main": "bin", "artisan": "x"}, hooks=["test -L .env && cp -L .env hook-saw-env && touch migrated"])
        self.assertEqual(code, 0); self.assertTrue((rel / "migrated").exists()); self.assertIn("APP_PORT=3107", (rel / "hook-saw-env").read_text())

    def test_failed_hook_leaves_the_live_site_alone(self):
        prev = self.s.SITES / "naan" / "releases" / "r0"; prev.mkdir(parents=True); self.s.switch("naan", prev)
        rel, code = self.release({"main": "bin"}, hooks=["false"])
        self.assertEqual(code, 1); self.assertEqual((self.s.SITES / "naan" / "current").resolve(), prev.resolve())

    def test_failed_health_check_rolls_back(self):
        prev = self.s.SITES / "naan" / "releases" / "r0"; prev.mkdir(parents=True); self.s.switch("naan", prev)
        rel, code = self.release({"main": "bin"}, health=("<urlopen error [Errno 111] Connection refused>", "u"))
        self.assertEqual(code, 3); self.assertEqual((self.s.SITES / "naan" / "current").resolve(), prev.resolve()); self.assertFalse((rel / ".lunova-ok").exists())

    # ---- the shared workflow ------------------------------------------------------------------------------------------------------------
    def test_workflow_builds_a_static_linux_binary_named_main_with_the_manifests_go_version(self):
        wf = (ROOT / ".github" / "workflows" / "deploy.yml").read_text()
        self.assertIn("actions/setup-go@v5", wf); self.assertIn("env.TYPE == 'go'", wf)
        self.assertIn("go-version-file: go.mod", wf); self.assertIn("GO_VERSION=$(yq -r '.go // \"\"'", wf)
        self.assertIn("CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build", wf); self.assertIn("-o main .", wf)


if __name__ == "__main__": unittest.main()
