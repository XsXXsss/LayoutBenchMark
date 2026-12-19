"""Verify the reviewer-owned catalog when replaying a local project capture."""
from collections import Counter
import json
from bench import DATA, REV, digest, need

BASE = DATA / "paper-v1"

def describe(raw, contract):
    """Intentionally limited to the records actually released at REV."""
    cells = {}
    stack = []
    models = Counter()
    calls = []
    for line in raw.decode("utf-8-sig").splitlines():
        tok = line.split()
        if not tok or tok[0].startswith("*"):
            continue
        if tok[0].lower() == ".subckt":
            name = tok[1].lower()
            need(name not in cells, "repeated subcircuit")
            cells[name] = (tok[2:], [])
            stack.append(name)
        elif tok[0].lower() == ".ends":
            name = stack.pop()
            need(len(tok) == 1 or tok[1].lower() == name, "unexpected .ends")
        else:
            need(stack and tok[0][0].upper() in ("X", "R"), "unrecognized line " + line)
            models_at = [i for i, v in enumerate(tok) if v.lower().startswith("sky130_fd_pr__")]
            if models_at:
                need(len(models_at) == 1, "ambiguous model")
                model = tok[models_at[0]]
                models[model] += 1
                cells[stack[-1]][1].append((model, None))
            else:
                need("=" not in line, "unhandled subcircuit instance parameters")
                calls.append(tok[-1].lower())
                cells[stack[-1]][1].append((tok[-1].lower(), len(tok)-2))
    top = contract["top"].lower()
    need(not stack and top in cells and
         [x.lower() for x in cells[top][0]] == [x.lower() for x in contract["ports"]],
         "wrong top or ordered ports")
    seen = set()
    def expand(name, ancestors):
        need(name not in ancestors, "recursive hierarchy")
        seen.add(name)
        leaves = Counter()
        for model, arity in cells[name][1]:
            if arity is None:
                leaves[model] += 1
            else:
                need(model in cells and arity == len(cells[model][0]), "bad child " + model)
                leaves.update(expand(model, ancestors | {name}))
        return leaves
    leaves = expand(top, set())
    need(set(cells) == seen and leaves, "unreachable or empty hierarchy")
    return dict(top=contract["top"], ports=cells[top][0], subcircuits=len(cells),
                primitive_statements=sum(models.values()), hierarchical_calls=len(calls),
                leaf_occurrences_before_m=sum(leaves.values()), models=dict(sorted(leaves.items())),
                families=sorted({model.split("__")[1].split("_")[0] for model in leaves}))


def verify(folder):
    doc = json.loads((folder/"catalog.json").read_bytes())
    source = json.loads((folder/"configs/paper-v1/sources.json").read_bytes())["sources"]
    known = {r["task_id"]: r["fixed_circuit_sha256"] for r in source}
    need(doc["revision"] == REV and len(doc["tasks"]) == len(known) == 40, "invalid collection")
    count = Counter()
    for t in doc["tasks"]:
        k = t["task_id"]
        need(t["files"]["circuit.spice"]["sha256"] == known.pop(k), "wrong DUT id")
        for fname, f in t["files"].items():
            need(f["path"] == f"tasks/{k}/environment/task/{fname}", "wrong path")
            data = (folder / f["path"]).read_bytes()
            need(digest(data) == f["sha256"], "changed file "+f["path"])
            if fname == "circuit.spice":
                need(all(t[key] == v for key, v in describe(data,t).items()), "catalog differs")
            count[fname] += 1
    need(count == {"circuit.spice":40, "lvs_reference.spice":33}, "missing input")
    print(REV, dict(count))
    return doc
