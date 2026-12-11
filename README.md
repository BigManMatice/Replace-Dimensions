Replace Dimensions - Minecraft (NeoForge / Vanilla) world tool

Copies one or more dimensions (Overworld, Nether, End) from a SOURCE world
into a TARGET world. Everything else in the target (level.dat, player data,
the dimensions you did not pick) is left untouched.

Before anything is changed, the tool ALWAYS checks that every selected
dimension of the source world has actually been generated and saved. If one
has not, nothing is touched. The old dimension data of the target world is
moved to a backup folder first, and rolled back automatically on errors.

Where each dimension is stored inside a world folder:
    Overworld -> region/, entities/, poi/   (world root)
    Nether    -> DIM-1/
    End       -> DIM1/

Usage:
    GUI:   python replace_dimensions.py
    CLI:   python replace_dimensions.py <source_world> <target_world> [--dims end]
           --dims accepts: overworld, nether, end (comma separated) or "all"
    Check: python replace_dimensions.py --check <world>
