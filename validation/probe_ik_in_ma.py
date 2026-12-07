"""Read-only probe: list IK handles in an ASCII .ma file.

Usage: python probe_ik_in_ma.py <path/to/scene.ma> [handle name filter]

Prints, per ikHandle: the start joint, the end effector, and the effector
parent (the end joint). Nothing in the scene is touched.
"""
import io
import re
import sys

CREATE = re.compile(r'createNode\s+(\S+)\s+-n\s+"([^"]+)"')
PARENT = re.compile(r'-p\s+"([^"]+)"')
CONNECT = re.compile(r'^connect(?:Attr)?\s+"([^"]+)"\s+"([^"]+)"')
START_ATTRS = ('.startJoint', '.hsj')
END_ATTRS = ('.endEffector', '.hee')


def main():
    path = sys.argv[1]
    needle = sys.argv[2] if len(sys.argv) > 2 else ''
    handles = {}
    effectors = {}
    start = {}
    end_eff = {}
    with io.open(path, 'r', encoding='utf-8', errors='replace') as handle:
        for line in handle:
            if ('ikHandle' not in line and 'ikEffector' not in line
                    and '.startJoint' not in line and '.endEffector' not in line
                    and '.hsj' not in line and '.hee' not in line):
                continue
            text = line.strip()
            if text.startswith('createNode'):
                found = CREATE.match(text)
                if not found:
                    continue
                kind, name = found.group(1), found.group(2)
                if kind == 'ikHandle':
                    handles[name] = text
                elif kind == 'ikEffector':
                    parent = PARENT.search(text)
                    effectors[name] = parent.group(1) if parent else ''
            elif text.startswith('connect'):
                found = CONNECT.match(text)
                if not found:
                    continue
                source, destination = found.group(1), found.group(2)
                node, attr = destination.rsplit('.', 1) if '.' in destination else (destination, '')
                if attr in ('startJoint', 'hsj'):
                    start[node] = source
                elif attr in ('endEffector', 'hee'):
                    end_eff[node] = source
    print('handles: {}'.format(len(handles)))
    for name in sorted(handles):
        if needle and needle not in name:
            continue
        effector = end_eff.get(name, '').rsplit('.', 1)[0]
        print('- {}\n    startJoint     = {}\n    endEffector    = {}\n    effectorParent = {}'.format(
            name, start.get(name, '?'), effector or '?',
            effectors.get(effector, '?') if effector else '?'))


if __name__ == '__main__':
    main()
