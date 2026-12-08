"""Soubory pres HA-MCP (ha_list_files / ha_read_file / ha_write_file / ha_delete_file, beta).
HA-MCP smi zapisovat a mazat jen v povolenych slozkach (vychozi www/, themes/, custom_templates/, dashboards/);
to vynucuje komponenta ha_mcp_tools. HADS navic povoluje jen www/ a jen soubory, ktere navrhl pripad.
V rezimu vyhledavani nastroju (ENABLE_TOOL_SEARCH) jsou nastroje skryte za ha_call_read_tool / ha_call_write_tool /
ha_call_delete_tool – argumenty proxy se zjisti z jejich inputSchema."""
import json, re

from . import mcp as mcp_mod, providers, writer

READ_TOOLS = {"ha_read_file", "ha_list_files"}
WRITE_TOOLS = {"ha_write_file", "ha_delete_file"}
PROXY = {"read": "ha_call_read_tool", "write": "ha_call_write_tool", "delete": "ha_call_delete_tool"}
PATH_OK = re.compile(r"^www/[\w.\-/ ]+$")
HELP = ("V HA-MCP zapni v Server Settings „Enable beta features“ a souborové nástroje (filesystem); "
        "potřebuješ i integraci HA-MCP File & YAML Tools (ha_mcp_tools).")


class FileToolError(Exception):
    pass


def safe_path(p):
    p = str(p or "").strip().lstrip("/")
    if p.startswith("local/"):
        p = "www/" + p[6:]  # /local/x = /config/www/x
    if p.startswith("config/"):
        p = p[7:]
    if ".." in p.split("/") or not PATH_OK.match(p):
        raise ValueError(f"cesta {p!r} není povolená (HADS maže jen soubory ve www/)")
    return p


class Files:
    def __init__(self, opts):
        url, tok = providers.resolve_mcp((opts or {}).get("ha_mcp_url"))
        if not url:
            raise FileToolError("adresa HA-MCP není zadaná (ha_mcp_url)")
        self.m = mcp_mod.MCP(url, tok, 30)
        self.m.initialize()
        self.tools = {t["name"]: t for t in self.m.list_tools()}

    def _proxy_args(self, proxy, inner, args):
        props = ((self.tools[proxy].get("inputSchema") or {}).get("properties") or {})
        nk = next((k for k in ("name", "tool_name", "tool") if k in props), "name")
        ak = next((k for k in ("arguments", "args", "params", "parameters") if k in props), "arguments")
        return {nk: inner, ak: args}

    def _call(self, inner, args, kind):
        if inner in self.tools:
            name, a = inner, args
        elif PROXY[kind] in self.tools:
            name, a = PROXY[kind], self._proxy_args(PROXY[kind], inner, args)
        else:
            raise FileToolError(f"HA-MCP nástroj {inner} není dostupný. " + HELP)
        res = self.m.request("tools/call", {"name": name, "arguments": a})
        txt = "".join(c.get("text", "") for c in res.get("content") or [] if isinstance(c, dict))
        try:
            data = json.loads(txt) if txt.strip().startswith(("{", "[")) else {"text": txt}
        except ValueError:
            data = {"text": txt}
        blob = json.dumps(data, ensure_ascii=False) + txt
        if "USER_APPROVAL_REQUIRED" in blob:
            raise FileToolError(f"HA-MCP vyžaduje tvé schválení nástroje {inner}: otevři nastavení HA-MCP → Tool Security Policy "
                                f"a povol {inner} (stačí jednou). HADS nic nezměnil.")
        if res.get("isError") or (isinstance(data, dict) and data.get("success") is False):
            raise FileToolError(f"{inner}: {str(data.get('error') or data.get('message') or txt)[:200]}")
        return data

    def available(self):
        return any(t in self.tools for t in ("ha_delete_file", PROXY["delete"]))

    def read(self, path):
        d = self._call("ha_read_file", {"path": path}, "read")
        return d.get("content") if isinstance(d, dict) and "content" in d else d.get("text")

    def exists(self, path):
        try:
            return self.read(path) is not None
        except FileToolError as e:
            if re.search(r"not found|no such|does not exist|neexist", str(e), re.I):
                return False
            raise

    def delete(self, path):
        writer.mcp_audit("ha_delete_file", path)
        return self._call("ha_delete_file", {"path": path}, "delete")

    def write(self, path, content):
        writer.mcp_audit("ha_write_file", path)
        return self._call("ha_write_file", {"path": path, "content": content, "overwrite": True}, "write")
