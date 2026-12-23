"""Replay the nine paper lookups with the Documa source tree on PYTHONPATH."""
from hashlib import sha256
import json
from pathlib import Path

from documa.collections import CollectionStore
from documa.collections.passages import locate_passages
from documa.interfaces.citation import verify_citations
from documa.interfaces.citation_fragments import check_fragments

ROOT = Path(__file__).resolve().parent
REFINEMENTS = {
    "FeatLens": "expansion DevEval",
    "LineageRAG": "grounding spans order",
    "PILAR": "oracle reranking",
}


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def locate(store, conn, did, query, *, normalized=False, page=None, all_regions=False):
    ids = []
    while True:
        if all_regions:
            result = store.search_at(conn, query=query, document_ids=[did], limit=3,
                                     offset=len(ids), allow_any_term=False, stable_order=True,
                                     keep_duplicate_sources=True)
            require(result["status"] == "ok", result)
            rows, more = result["results"], result["has_more"]
        else:
            _, rows, more = locate_passages(store, conn, query, did, page, len(ids), normalized)
        ids.extend(row["block_id"].split("_", 3)[-1] for row in rows)
        require(len(ids) == len(set(ids)), "duplicate cursor results")
        if not more:
            return ids
        require(rows, "empty page before continuation")


def main():
    index = json.loads((ROOT / "index.json").read_text(encoding="utf-8"))
    baseline = json.loads((ROOT / "probes.json").read_text(encoding="utf-8"))
    path = ROOT / index["file"]
    with path.open("rb") as source:
        digest = sha256()
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    require(digest.hexdigest() == index["sha256"], "Collection changed since review")
    results = []
    verified = 0
    with CollectionStore.open(path) as store, store.connection() as conn:
        conn.execute("BEGIN")
        require(store.continuation_context(conn)[1] == baseline["generation"], "generation mismatch")
        require(conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "integrity")
        require(not conn.execute("PRAGMA foreign_key_check").fetchall(), "foreign keys")
        for paper, probe in zip(index["documents"], baseline["probes"], strict=True):
            did, name = paper["document_id"], paper["name"]
            require(did == probe["document_id"], name)
            require(sha256(store.read_original(did)).hexdigest() == paper["sha256"], name)
            doc = store.read_document_at(conn, did, [], full=True)
            checks = [
                dict(kind="text", block_id=a["source_block_id"], quote=a["anchor"],
                     start_char=a["start_char"], end_char=a["end_char"])
                for a in paper["anchors"]
            ]
            require(verify_citations(doc, [c["block_id"] for c in checks])["overall_valid"], name)
            checked = check_fragments(doc, checks)["items"]
            for result, anchor in zip(checked, paper["anchors"], strict=True):
                require(result["state"] == "verified" and result["locator"]["page"] == anchor["page"], result)
                verified += 1
            target = probe["target_block"]
            hits = locate(store, conn, did, probe["query"])
            rank = hits.index(target) + 1 if target in hits else None
            require(rank == probe["target_rank"] and hits[:3] == probe["top3"]
                    and len(hits) == probe["match_count"], name)
            row = dict(name=name, query=probe["query"], target=target, rank=rank)
            if target not in hits[:3]:
                opts = {}
                if name == "RepoAtlas":
                    opts = dict(normalized=True, page=6)
                elif name == "TRACE":
                    opts = dict(all_regions=True)
                query = REFINEMENTS.get(name, probe["query"])
                retry = locate(store, conn, did, query, **opts)
                require(target in retry[:3], (name, retry[:3]))
                row["assisted"] = dict(query=query, rank=retry.index(target) + 1, **opts)
            results.append(row)
    print(json.dumps(dict(verified_anchors=verified, probes=results), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
