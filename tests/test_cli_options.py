"""Every option a command reads has to be one its parser defines.

On 2026-12-23 the daily run fetched every board and then stopped, because
`run` read args.dry_run and has no --dry-run. Tests that call a command with
a hand-made Namespace cannot see that.
"""

import argparse
import ast
from pathlib import Path

from autoapply import cli


def _parser():
    class Built(Exception):
        pass
    kept = []

    def stop(self, *args, **kwargs):
        kept.append(self)
        raise Built
    before = argparse.ArgumentParser.parse_args
    argparse.ArgumentParser.parse_args = stop
    try:
        cli.main(["run"])
    except Built:
        pass
    finally:
        argparse.ArgumentParser.parse_args = before
    return kept[0]


def test_no_command_reads_an_option_its_parser_lacks():
    parser = _parser()
    commands = next(a for a in parser._actions
                    if isinstance(a, argparse._SubParsersAction)).choices
    code = {n.name: n for n in ast.parse(Path(cli.__file__).read_text()).body
            if isinstance(n, ast.FunctionDef)}
    everywhere = {a.dest for a in parser._actions}
    assert "run" in commands
    for name, sub in commands.items():
        known = everywhere | {a.dest for a in sub._actions} | set(sub._defaults)
        read = {n.attr for n in ast.walk(code[sub._defaults["func"].__name__])
                if isinstance(n, ast.Attribute)
                and isinstance(n.value, ast.Name) and n.value.id == "args"}
        assert not read - known, (name, read - known)
