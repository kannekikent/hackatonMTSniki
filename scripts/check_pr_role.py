"""Validate a PR author's assigned role independently of its branch prefix."""
import argparse
import sys

ROLE_AUTHORS = {
    'a': 'lit-kostyan',
    'b': 'flidwsws',
    'c': 'duckl1ngg',
    'coord': 'kannekikent',
}


def assigned_role(author, branch):
    if branch == 'chore/INIT-01-bootstrap':
        role = 'coord'
    else:
        role, separator, task = branch.partition('/')
        if not separator or not task or role not in ROLE_AUTHORS:
            raise ValueError('Unsupported branch prefix; use a/, b/, c/ or coord/.')
    if author.casefold() != ROLE_AUTHORS[role].casefold():
        raise ValueError('PR author does not match the assigned branch role.')
    return role


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--author', required=True)
    parser.add_argument('--branch', required=True)
    args = parser.parse_args()
    try:
        role = assigned_role(args.author, args.branch)
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    print(role)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
