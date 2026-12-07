"""Read-only probe: print raw .ma lines that mention a given string.

Usage: python probe_ma_lines.py <path/to/scene.ma> <needle> [limit]
"""
import io
import sys


def main():
    path, needle = sys.argv[1], sys.argv[2]
    limit = int(sys.argv[3]) if len(sys.argv) > 3 else 60
    count = 0
    with io.open(path, 'r', encoding='utf-8', errors='replace') as handle:
        for number, line in enumerate(handle, 1):
            if needle in line:
                print('{}: {}'.format(number, line.rstrip()))
                count += 1
                if count >= limit:
                    break
    print('lines shown: {}'.format(count))


if __name__ == '__main__':
    main()
