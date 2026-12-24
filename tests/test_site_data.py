"""The public page's data files (site/data/) must agree with the pipeline's outputs."""

import json
from pathlib import Path

import pandas as pd
import pytest

from src.config import BLOC_COLS, DATA_PROCESSED, KNESSET_IDS

SITE_DATA = Path(__file__).resolve().parent.parent / "site" / "data"


@pytest.fixture(scope="module")
def towns():
    return json.loads((SITE_DATA / "towns.geojson").read_text(encoding="utf-8"))["features"]


@pytest.fixture(scope="module")
def cantons():
    return {c["id"]: c for c in json.loads((SITE_DATA / "cantons.json").read_text(encoding="utf-8"))}


@pytest.fixture(scope="module")
def meta():
    return json.loads((SITE_DATA / "meta.json").read_text(encoding="utf-8"))


def test_every_municipality_appears_once_in_its_canton(towns):
    final = dict(pd.read_csv(DATA_PROCESSED / "cantons_final.csv").values)
    page = {f["properties"]["he"]: f["properties"]["canton"] for f in towns}
    assert len(page) == len(towns) == len(final)
    assert page == final


def test_town_names_and_shares_match_the_features(towns):
    feats = pd.read_csv(DATA_PROCESSED / "political_features.csv").set_index("municipality")
    for f in towns:
        p = f["properties"]
        assert p["he"] and p["en"], p
        for i, bloc in enumerate(BLOC_COLS):
            assert p["blocs"][i] == pytest.approx(feats.loc[p["he"], f"{bloc}_avg"], abs=0.051), (p["he"], bloc)
        assert set(p["votes"]) == {str(k) for k in KNESSET_IDS}


def test_canton_per_election_matches_the_per_election_maps(towns):
    for k in KNESSET_IDS:
        per = dict(pd.read_csv(DATA_PROCESSED / "per_election" / f"knesset_{k}.csv").values)
        assert {f["properties"]["he"]: f["properties"]["elections"][str(k)] for f in towns} == per


def test_canton_summaries_match_the_report_table(cantons):
    stats = pd.read_csv(DATA_PROCESSED / "cantons_final_stats.csv").set_index("canton")
    assert set(cantons) == set(stats.index)
    for cid, row in stats.iterrows():
        c = cantons[cid]
        assert c["towns"] == row["n_municipalities"] and c["voters"] == row["total_voters"]
        assert c["blocs"] == [row[f"{b}_pct"] for b in BLOC_COLS]
        assert c["he"] and c["en"] and c["color"].startswith("#")
        assert len(c["largest"]) == min(5, row["n_municipalities"])


def test_headline_numbers_come_from_the_results(meta, towns):
    stab = pd.read_csv(DATA_PROCESSED / "stability_results.csv").set_index("config")["mean_ari"]
    assert meta["stability_ari"] == round(stab["NMF_5 / Cosine / Louvain"], 3)
    changes = pd.read_csv(DATA_PROCESSED / "per_election" / "per_election_changes.csv")
    assert meta["towns_never_moved"] == int((changes["n_differ"] == 0).sum())
    assert meta["towns"] == len(towns)
    tests = pd.read_csv(DATA_PROCESSED / "canton_tests.csv")
    assert meta["heldout"]["pairs"] == len(tests)
    assert meta["heldout"]["significant"] == int((tests["p_holm"] < 0.05).sum())
    assert set(meta["elections"]) == {str(k) for k in KNESSET_IDS}
    assert all(e["short"].endswith(e["en"].split()[-1]) for e in meta["elections"].values())


def test_town_file_stays_small_enough_for_phones():
    assert (SITE_DATA / "towns.geojson").stat().st_size < 2_000_000


def test_share_preview_image_has_the_standard_size():
    from PIL import Image

    with Image.open(SITE_DATA.parent / "og.png") as img:
        assert img.size == (1200, 630)


def test_committed_page_data_is_what_the_builder_writes(tmp_path):
    """Everything the page shows (vote tables, colors, largest towns, meta, preview image) is current."""
    import sys

    sys.path.insert(0, str(SITE_DATA.parent.parent / "scripts"))
    import build_site_data

    build_site_data.main(tmp_path)
    for name in ("towns.geojson", "cantons.json"):
        assert json.loads((tmp_path / "data" / name).read_text(encoding="utf-8")) == \
            json.loads((SITE_DATA / name).read_text(encoding="utf-8")), name
    fresh, committed = (json.loads((d / "meta.json").read_text(encoding="utf-8")) for d in (tmp_path / "data", SITE_DATA))
    fresh.pop("built"), committed.pop("built")
    assert fresh == committed
    assert (tmp_path / "og.png").read_bytes() == (SITE_DATA.parent / "og.png").read_bytes()


def test_static_page_text_matches_the_data(meta):
    """The description in index.html (shown before the script runs and in link previews)."""
    html = (SITE_DATA.parent / "index.html").read_text(encoding="utf-8")
    years = [e["en"].split()[-1] for e in meta["elections"].values()]
    assert f"{meta['towns']} רשויות" in html
    assert f"{years[0]}–{years[-1]}" in html
    count = {5: "חמש", 6: "שש", 7: "שבע"}[len(years)]
    assert f"{count} מערכות" in html


def test_rtl_text_plugin_is_served_from_the_site():
    """No third-party script without an integrity check: the plugin is a pinned local copy."""
    import hashlib

    plugin = SITE_DATA.parent / "vendor" / "mapbox-gl-rtl-text.min.js"
    assert hashlib.sha256(plugin.read_bytes()).hexdigest() == \
        "142f4fc31b4911887bacfea4df1813df67be28dfcb4c56e3f8f576f2e6fdf5d2"  # v0.2.3, same on unpkg and jsDelivr
    assert (SITE_DATA.parent / "vendor" / "mapbox-gl-rtl-text.LICENSE.md").exists()
    js = (SITE_DATA.parent / "app.js").read_text(encoding="utf-8")
    assert "vendor/mapbox-gl-rtl-text.min.js" in js and "mapbox-gl-rtl-text@" not in js


def test_coalition_shares_on_the_page_come_from_the_results(towns, cantons, meta):
    shares = pd.read_csv(DATA_PROCESSED / "coalition_shares.csv")
    by_town = {(r.municipality, str(r.knesset)): r.coalition_pct for r in shares.itertuples()}
    for f in towns:
        p = f["properties"]
        assert set(p["coalition"]) == {"24", "25", "26"}
        for k, v in p["coalition"].items():
            assert v == pytest.approx(by_town[(p["he"], k)], abs=0.051)
    table = pd.read_csv(DATA_PROCESSED / "canton_coalition.csv")
    for r in table.itertuples():
        assert cantons[r.canton]["coalition"][str(r.knesset)] == r.coalition_pct
    assert set(meta["coalition"]) == {"24", "25", "26"}
    assert all(meta["coalition"][k]["he"] and meta["coalition"][k]["en"] and meta["coalition"][k]["lists_he"]
               for k in meta["coalition"])


def test_page_credits_the_collaborator_and_links_the_paper(meta):
    assert meta["links"]["paper"] == "https://arxiv.org/abs/2603.11805"
    js = (SITE_DATA.parent / "app.js").read_text(encoding="utf-8")
    assert "בשיתוף פרופ׳ יוליה אלעד־שטרנגר, אוניברסיטת הבונדסוור במינכן" in js
    assert "with Prof. Julia Elad-Strenger, Bundeswehr University Munich" in js
    assert js.count("${l.paper}") == 2  # Hebrew and English footers


def test_the_election_said_to_differ_most_does(meta):
    changes = pd.read_csv(DATA_PROCESSED / "per_election" / "per_election_changes.csv")
    differ = {k: int((changes[f"knesset_{k}"] != changes["primary"]).sum()) for k in KNESSET_IDS}
    most = max(differ.values())
    assert meta["differs_most"] == [str(k) for k in KNESSET_IDS if differ[k] == most]
    js = (SITE_DATA.parent / "app.js").read_text(encoding="utf-8")
    assert "${m.testYear} שונות יותר מכולן" not in js and "${m.testYear} differs most" not in js
