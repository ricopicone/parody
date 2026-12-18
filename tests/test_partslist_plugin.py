"""Parts-list plugin: general-catalog generation, marker parsing, and the
pipeline-aware transform (expand for artifact, drop for print)."""

import yaml

from parody.plugins import content_transforms
from parody.plugins.partslist import (
    generate_general_catalog,
    generate_general_catalog_tex,
    generate_parts_data,
    make_artifact_hook,
    make_transform,
)

DB = {
    "ts": {
        "T1": {
            "description": "first target system",
            "target-computer": {
                "name": "NI myRIO 1900",
                "description": "A single-board computer.",
                "hash": "tc",
                "quantity": "1",
                "System on a chip (SoC)": "Xilinx Z-7010",
                "suppliers": {"NI": {"url": "https://ni.com"}},
            },
            "ui": {
                "keypad": {"kind": "input", "name": "Grayhill 88BB2",
                           "hash": "kp", "Keys": "16"},
            },
        },
    },
    "ds": {
        "D1": {"description": "first dev system", "ide": "Eclipse"},
    },
}


def _flat():
    from parody.plugins.versioning import flatten_versions
    return flatten_versions(DB)


def test_generate_general_catalog_structure():
    md = generate_general_catalog(_flat(), ts_version="T1", ds_version="D1")
    # general TS heading + subsystem anchors with the canonical hashes
    assert '## General T1 target system {#general-target-system-T1 .ts .T1 h="wp"}' in md
    assert '{#target-computer .ts .T1 h="a6"}' in md
    assert "NI myRIO 1900" in md and "Xilinx Z-7010" in md
    assert '<div class="version-list-item">System on a chip (SoC): Xilinx Z-7010</div>' in md
    # suppliers/quantity are skipped in the general catalog
    assert "ni.com" not in md
    assert "Total quantity" not in md
    # general DS blurb with its IDE
    assert '## General D1 development system {#general-development-system-D1 .ds .D1 h="2b"}' in md
    assert "Eclipse" in md


def test_catalog_respects_active_version():
    md = generate_general_catalog(_flat(), ts_version="T1", ds_version=None)
    assert "General T1 target system" in md
    assert "development system" not in md  # ds not requested


def _project_meta():
    return {"parts_list": {"tracks": {"ts": "T1", "ds": "D1"}}}


def test_transform_expands_for_artifact(tmp_path):
    (tmp_path / "versions.yaml").write_text(yaml.safe_dump(DB))
    transform = make_transform(_project_meta()["parts_list"], tmp_path,
                               target="artifact")
    out = transform("before\n\n[]{.parts-list .ts}\n\nafter")
    assert "General T1 target system" in out
    assert "[]{.parts-list" not in out  # marker consumed
    assert "before" in out and "after" in out


def test_transform_drops_for_print(tmp_path):
    (tmp_path / "versions.yaml").write_text(yaml.safe_dump(DB))
    transform = make_transform(_project_meta()["parts_list"], tmp_path,
                               target="print")
    out = transform("before\n\n[]{.parts-list .ts}\n\nafter")
    assert "General T1 target system" not in out
    assert "[]{.parts-list" not in out  # marker removed, not expanded


def test_marker_selects_track(tmp_path):
    (tmp_path / "versions.yaml").write_text(yaml.safe_dump(DB))
    transform = make_transform(_project_meta()["parts_list"], tmp_path,
                               target="artifact")
    ts_only = transform("[]{.parts-list .ts}")
    assert "target system" in ts_only and "development system" not in ts_only
    ds_only = transform("[]{.parts-list .ds}")
    assert "development system" in ds_only and "target system" not in ds_only


def test_content_transforms_passes_target(tmp_path):
    (tmp_path / "versions.yaml").write_text(yaml.safe_dump(DB))
    text = "[]{.parts-list .ts}"
    art = content_transforms(_project_meta(), tmp_path, target="artifact")
    prn = content_transforms(_project_meta(), tmp_path, target="print")
    assert "General T1 target system" in art[0](text)
    assert prn[0](text).strip() == ""  # print drops it


# --- LaTeX (print) general catalog -----------------------------------------


def test_generate_general_catalog_tex_structure():
    tex = generate_general_catalog_tex(_flat(), "T1")
    # standard sectioning with hashref labels for cross-refs (not meta's 3-arg)
    assert r"\section{General T1 target system}" in tex
    assert r"\label{general-target-system-T1}" in tex and r"\label{wp}" in tex
    assert r"\label{a6}" in tex  # target-computer subsystem hashref
    # component specs become \item rows; suppliers/quantity are skipped
    assert r"\item System on a chip (SoC): Xilinx Z-7010" in tex
    assert "ni.com" not in tex and "Total quantity" not in tex
    # every \begin{enumerate} is matched (an imbalance would break the build)
    assert tex.count(r"\begin{enumerate}") == tex.count(r"\end{enumerate}")


def test_generate_general_catalog_tex_ds_blurb():
    tex = generate_general_catalog_tex(_flat(), "D1")
    assert r"\section{General D1 development system}" in tex
    assert "Eclipse" in tex
    assert r"\begin{enumerate}" not in tex  # DS general is a blurb, no enumeration


def test_transform_expands_input_for_print(tmp_path):
    (tmp_path / "versions.yaml").write_text(yaml.safe_dump(DB))
    md = "intro\n\n```{=latex}\n\\input{sec-versions-list-ed1-T1-general}\n```\n"
    prn = make_transform(_project_meta()["parts_list"], tmp_path, target="print")
    out = prn(md)
    assert "\\input{" not in out  # the include is replaced...
    assert r"\section{General T1 target system}" in out  # ...with the catalog
    # the same include is left untouched for the web pipeline
    art = make_transform(_project_meta()["parts_list"], tmp_path, target="artifact")
    assert "\\input{sec-versions-list-ed1-T1-general}" in art(md)


# --- structured systems catalog (P3) ---------------------------------------

PARTS_DB = {
    "ts": {
        "T1": {
            "description": "first target system",
            "target-computer": {
                "name": "NI myRIO 1900", "kind": "single-board computer",
                "description": "An SBC.", "hash": "tc", "quantity": "1",
                "System on a chip (SoC)": "Xilinx Z-7010",
                "suppliers": {"NI": {"url": "https://ni.com"}},
            },
            "ui": {
                "keypad": {
                    "kind": "input", "name": "Keypad", "hash": "kp", "Keys": "16",
                    "specific": {"0": {
                        "name": "Grayhill 88BB2", "hash": "g8",
                        "description": "A 16-key keypad.",
                        "suppliers": {"Digi-Key": {"url": "https://digikey.com/x"},
                                      "Mouser": {"url": "https://mouser.com/y"}},
                    }},
                },
            },
            "prototyping": {
                "nand": {
                    "kind": "NAND IC", "name": "A NAND IC", "hash": "nd",
                    "unspecific": {"0": {
                        "name": "TI SN7438N", "hash": "sn",
                        "suppliers": {"Mouser": {"url": "https://mouser.com/z"}},
                    }},
                },
            },
        },
        "T2": {"description": "second target",
               "target-computer": {"name": "Raspberry Pi 5", "hash": "pi"}},
    },
    "ds": {"D1": {"description": "first dev"}, "D2": {"description": "second dev"}},
}


def _parts_flat():
    from parody.plugins.versioning import flatten_versions
    return flatten_versions(PARTS_DB)


def test_generate_parts_data_shape():
    systems = generate_parts_data(_parts_flat(), ts_version="T1", ds_version="D1")
    assert [s["version"] for s in systems] == ["T1", "D1"]
    ts = systems[0]
    assert ts["track"] == "ts" and ts["title"] == "T1 target system"
    comps = {c["subsystem"]: c for c in ts["components"]}
    # subsystem-as-component (target-computer) carries name + specs + suppliers
    tc = comps["target-computer"]
    assert tc["name"] == "NI myRIO 1900"
    assert ["System on a chip (SoC)", "Xilinx Z-7010"] in tc["specs"]
    assert {"name": "NI", "url": "https://ni.com"} in tc["suppliers"]
    # grouped component (ui-keypad) with a specific choice + its suppliers
    kp = comps["ui-keypad"]
    assert kp["name"] == "Keypad" and kp["subsystem_title"] == "user interface subsystem"
    choice = kp["choices"][0]
    assert choice["kind"] == "specific" and choice["name"] == "Grayhill 88BB2"
    assert len(choice["suppliers"]) == 2
    # unspecific choices are captured too
    nand = comps["prototyping-nand"]
    assert nand["choices"][0]["kind"] == "unspecific"


def test_artifact_hook_attaches_parts(tmp_path):
    (tmp_path / "versions.yaml").write_text(yaml.safe_dump(PARTS_DB))
    hook = make_artifact_hook({"tracks": {"ts": "T1", "ds": "D1"}}, tmp_path)
    artifact = hook({"chapters": []})
    assert [s["version"] for s in artifact["parts"]] == ["T1", "D1"]


def test_parts_are_per_edition(tmp_path):
    """Each edition's artifact carries its own active version's parts."""
    import json

    from parody.build import build_editions
    from parody.cli import main
    project_dir = tmp_path / "pbook"
    assert main(["init", str(project_dir), "--title", "P", "--author", "A"]) == 0
    (project_dir / "versions.yaml").write_text(yaml.safe_dump(PARTS_DB))
    meta = yaml.safe_load((project_dir / "parody.yaml").read_text())
    meta["parts_list"] = {"source": "versions.yaml", "tracks": {"ts": "T1"}}
    meta["editions"] = [
        {"id": "ed1", "tracks": {"ts": "T1", "ds": "D1"}},
        {"id": "ed2", "tracks": {"ts": "T2", "ds": "D2"}},
    ]
    (project_dir / "parody.yaml").write_text(yaml.safe_dump(meta))
    out = tmp_path / "art"
    build_editions(project_dir, out, convert_jupytext=False)
    ed1 = json.loads((out / "pbook.ed1.json").read_text())
    ed2 = json.loads((out / "pbook.ed2.json").read_text())
    assert [s["version"] for s in ed1["parts"]] == ["T1", "D1"]
    assert [s["version"] for s in ed2["parts"]] == ["T2", "D2"]


DS_PARTS_DB = {
    "ts": {"T1": {"description": "first target",
                  "target-computer": {"name": "NI myRIO 1900", "hash": "tc"}}},
    "ds": {
        "D1": {
            "description": "VS Code with a development container",
            "container-engine": {
                "kind": "Container engine", "general": True, "hash": "wy",
                "specific": {"0": {
                    "name": "Docker Desktop (Windows and macOS)", "hash": "zn",
                    "suppliers": {"Docker": {"url": "https://www.docker.com/"}},
                }},
            },
            "ide": {
                "name": "Visual Studio Code (VS Code)", "kind": "IDE",
                "hash": "id", "description": "A code editor.",
                "suppliers": {"Microsoft": {"url": "https://code.visualstudio.com/"}},
            },
            "variants": {},
        },
    },
}


def test_development_system_components_come_from_its_own_subsystems():
    """A development system has none of the target-system subsystems
    (target computer, user interface, ...), so its own entries are its
    components, in order, each titled by its kind."""
    from parody.plugins.versioning import flatten_versions
    systems = generate_parts_data(flatten_versions(DS_PARTS_DB),
                                  ts_version="T1", ds_version="D1")
    ds = systems[1]
    assert ds["title"] == "D1 development system"
    assert [c["subsystem"] for c in ds["components"]] == ["container-engine", "ide"]
    engine, ide = ds["components"]
    # an entry with no name of its own is titled by its kind, said once
    assert engine["name"] == "" and engine["subsystem_title"] == "Container engine"
    assert engine["kind"] == ""
    assert engine["choices"][0]["name"] == "Docker Desktop (Windows and macOS)"
    assert engine["choices"][0]["suppliers"] == [
        {"name": "Docker", "url": "https://www.docker.com/"}]
    # a named entry keeps its name and kind
    assert ide["name"] == "Visual Studio Code (VS Code)" and ide["kind"] == "IDE"
    assert ide["suppliers"] == [
        {"name": "Microsoft", "url": "https://code.visualstudio.com/"}]
    # the target system is unchanged
    assert [c["subsystem"] for c in systems[0]["components"]] == ["target-computer"]


def test_a_system_with_only_a_description_has_no_components():
    systems = generate_parts_data(_parts_flat(), ts_version="T1", ds_version="D1")
    assert systems[1]["components"] == []


def test_web_catalog_subsystem_headings_start_with_a_capital():
    """The subsystem names are lowercase so they read inside a sentence; as
    headings they start with a capital, like every other heading."""
    md = generate_general_catalog(_flat(), ts_version="T1")
    headings = [ln for ln in md.splitlines() if ln.startswith("### ")]
    assert headings
    for h in headings:
        assert h[4].isupper(), h


def test_development_system_blurb_names_a_dict_ide_and_no_vm():
    """D1's IDE is an entry of its own (a dict with a name), and D1 runs a
    container, so the blurb names the IDE and says nothing of a VM."""
    from parody.plugins.versioning import flatten_versions
    flat = flatten_versions(DS_PARTS_DB)
    md = generate_general_catalog(flat, ds_version="D1")
    tex = generate_general_catalog_tex(flat, "D1")
    for out in (md, tex):
        assert "{'name'" not in out
        assert "virtual machine" not in out.lower()
        assert "Visual Studio Code (VS Code)" in out


# --- specific systems (T1a on T1, D1a on D1) --------------------------------




def _config_db():
    import copy
    db = copy.deepcopy(PARTS_DB)
    db["ts"]["T1"]["ui"]["keypad"]["specific"]["1"] = {
        "name": "Old keypad", "hash": "ok"}
    db["ts-specific"] = {
        "T1a": {
            "description": "A T1 system with a Grayhill keypad.",
            "ts": "T1", "ts-specific": True, "setup": "/t1a-setup",
            "image": "figures/T1a.jpg",
            "target-computer": "tc",
            "ui": {"keypad": "g8"},
            "prototyping": {"nand": "sn"},
            "variants": {},
        },
        "T2": {"description": "placeholder", "variants": {}},
    }
    db["ds"]["D1"]["ide-extensions"] = {
        "kind": "VS Code extensions", "hash": "ex",
        "specific": {"0": {"name": "Dev Containers", "hash": "dc"}}}
    db["ds-specific"] = {
        "D1a": {
            "description": "A D1 system with the D1a image.",
            "ds": "D1", "ts": "T1", "ds-specific": True,
            "version": "D1a.2", "setup": "/d1a-setup",
            "url-workspace": "https://github.com/x/y",
            "ide-extensions": "dc",
            "variants": {},
        },
    }
    return db


def _config_systems():
    from parody.plugins.versioning import flatten_versions
    return generate_parts_data(flatten_versions(_config_db()),
                               ts_version="T1", ds_version="D1")


def test_a_system_lists_the_specific_systems_built_on_it():
    ts, ds = _config_systems()
    assert ts["configurations"] == [{
        "version": "T1a", "description": "A T1 system with a Grayhill keypad.",
        "setup": "/t1a-setup", "release": ""}]
    # D1a names T1 as its target system too, but it is built on D1 only
    assert ds["configurations"] == [{
        "version": "D1a", "description": "A D1 system with the D1a image.",
        "setup": "/d1a-setup", "release": "D1a.2"}]


def test_each_part_names_the_specific_systems_that_use_it():
    ts, ds = _config_systems()
    comps = {c["subsystem"]: c for c in ts["components"]}
    # a subsystem that is itself a part (the target computer)
    assert comps["target-computer"]["configurations"] == ["T1a"]
    keypads = {ch["name"]: ch for ch in comps["ui-keypad"]["choices"]}
    assert keypads["Grayhill 88BB2"]["configurations"] == ["T1a"]
    assert keypads["Old keypad"]["configurations"] == []
    assert comps["ui-keypad"]["configurations"] == []
    assert comps["prototyping-nand"]["choices"][0]["configurations"] == ["T1a"]
    ext = ds["components"][0]
    assert ext["choices"][0]["configurations"] == ["D1a"]


def test_a_system_with_no_specific_systems_lists_none():
    systems = generate_parts_data(_parts_flat(), ts_version="T1", ds_version="D1")
    assert systems[0]["configurations"] == []
    comps = {c["subsystem"]: c for c in systems[0]["components"]}
    assert comps["ui-keypad"]["choices"][0]["configurations"] == []
