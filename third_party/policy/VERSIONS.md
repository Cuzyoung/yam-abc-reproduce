# Vendored policy backends

Snapshots vendored from the `yam-abc` branches of the private staging forks
(now archived under github.com/Seagull-Y after serving their purpose) — plain
directories, not submodules, per the "current version works; re-vendor on a
major upstream release" maintenance policy. Nested submodules of the
upstreams (molmoact2's top-level lerobot/YAM/EVA_DROID, openpi's
aloha/libero) are examples/reference code the pipeline never imports and are
intentionally not included (molmoact2 training uses its own in-tree
`experiments/lerobot`).

| backend | vendored commit | upstream |
|---|---|---|
| openpi | 5f3fbb3f2429bc6b1342b1c6502a74113eb28747 | Physical-Intelligence/openpi |
| molmoact2 | 78b323996d805bf581cbc8359a795cdf758fb304 | allenai/MolmoAct |
| abc | 282e153055b422d9753400d765b48085cc842746 | amazon-far/abc |

Also intentionally excluded (upstream-.gitignore'd, non-functional): IDE
settings, lerobot test fixtures (`experiments/lerobot/tests/artifacts/`), and
demo videos (`abc/assets/*.mp4`).

## No Git LFS in a vendored snapshot

The first vendoring pass left five files of that excluded fixture set behind as
Git LFS *pointers* (`experiments/lerobot/tests/artifacts/cameras/`, ~130 bytes
each) plus lerobot's `.gitattributes` LFS filters. This repo has no LFS store,
so those pointers named objects no server holds: cloning with git-lfs installed
failed in the smudge filter, and cloning without it produced text stubs where
PNGs belonged. The pointers are deleted and that `.gitattributes` now marks the
same patterns `binary` instead of `filter=lfs ...` -- the one local edit inside
a vendored tree, kept because re-vendoring must not reintroduce the trap.

So: when re-vendoring, copy from a checkout whose LFS content is either fully
fetched or fully excluded, never a mix. `tests/test_no_git_lfs.py` fails the
suite if either half comes back.
