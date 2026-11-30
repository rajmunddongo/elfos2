"""Small hand-built maps for rule tests."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
BOT_DIR = os.path.join(ROOT, "bot")
if BOT_DIR not in sys.path:
    sys.path.insert(0, BOT_DIR)

from sim.mapgen import MapSpec  # noqa: E402


def make_spec(edges, gifts, n_elves=1, n_goblins=1, elf_starts=None, goblin_starts=None,
              n_roadblocks=1, n_slow_tiles=1, slow_ticks=8, t_max=100, n_nodes=None):
    """edges: (u, v, weight) triples; gifts: {gift id: destination node}."""
    graph: dict = {}
    for u, v, w in edges:
        graph.setdefault(u, {})[v] = w
        graph.setdefault(v, {})[u] = w
    if n_nodes is None:
        n_nodes = max(graph) + 1
    for v in range(n_nodes):
        graph.setdefault(v, {})
    free = [v for v in range(n_nodes) if v not in set(gifts.values())]
    return MapSpec(seed=1, kind="grid", n_nodes=n_nodes, n_elves=n_elves, n_goblins=n_goblins,
                   n_gifts=len(gifts), n_roadblocks=n_roadblocks, n_slow_tiles=n_slow_tiles,
                   slow_ticks=slow_ticks, t_max=t_max, graph=graph, gift_dests=dict(gifts),
                   default_elf_starts=list(elf_starts) if elf_starts else [free[0]] * n_elves,
                   default_goblin_starts=list(goblin_starts) if goblin_starts else [free[-1]] * n_goblins)


def path(n, w=1):
    return [(i, i + 1, w) for i in range(n - 1)]


def square():
    """0-1-2-3-0, all roads 1 tick."""
    return [(0, 1, 1), (1, 2, 1), (2, 3, 1), (3, 0, 1)]


def grid(w, h, weight=1):
    """A w x h grid, node id = y * w + x."""
    edges = []
    for y in range(h):
        for x in range(w):
            if x + 1 < w:
                edges.append((y * w + x, y * w + x + 1, weight))
            if y + 1 < h:
                edges.append((y * w + x, (y + 1) * w + x, weight))
    return edges


def graph_of(edges, n_nodes=None):
    """init-style graph {"u": {"v": w}} from (u, v, w) triples."""
    graph: dict = {}
    for u, v, w in edges:
        graph.setdefault(str(u), {})[str(v)] = w
        graph.setdefault(str(v), {})[str(u)] = w
    return graph


def init_graph(spec):
    return {str(u): {str(v): w for v, w in nb.items()} for u, nb in spec.graph.items()}
