import filecmp
import os
import shutil
import sys
from contextlib import ExitStack
from decimal import Decimal
from io import StringIO
from typing import List
from unittest import mock

import pytest
from recipemd.cli.main import (Exit, _bump_headings, _default_export_folder,
                               _export_filename, _get_flattened_recipe, _round_type,
                               _yield_completer, parser, run)
from recipemd.data import Amount, Ingredient, Recipe, RecipeParser
from yarl import URL


@pytest.mark.parametrize(
    'type,dir,arguments',
    [
        ('valid', 'basic', []),
        ('valid', 'title', ['-t']),
        ('valid', 'ingredients', ['-i']),
        ('valid', 'json', ['-j']),
        ('valid', 'multiply', ['-m2']),
        ('valid', 'yield', ['-y', '10 servings']),
        ('valid', 'flatten', ['-f']),
        ('invalid', 'yield_no_matching', ['-y', '500 ml']),
        ('invalid', 'yield_required_invalid', ['-y', 'cheese']),
        ('invalid', 'multiply_unit', ['-m', '500 ml']),
        ('invalid', 'multiply_invalid', ['-m', 'cheese']),
        ('invalid', 'invalid_recipe', []),
    ]
)
def test_valid_args(type: str, dir: str, arguments: List[str]):
    test_dir = os.path.join(os.path.dirname(__file__), 'test_main', type, dir)
    input_file = os.path.join(test_dir, 'input.md')
    with ExitStack() as stack:
        stack.enter_context(mock.patch('sys.argv', [''] + arguments + [input_file]))
        stack.enter_context(mock.patch('sys.stdout', new_callable=StringIO))
        stack.enter_context(mock.patch('sys.stderr', new_callable=StringIO))
        if type == 'invalid':
            with pytest.raises(Exit):
                run()
        else:
            run()
        actual_stdout = sys.stdout.getvalue()  # type: ignore
        actual_stderr = sys.stderr.getvalue()  # type: ignore

    expected_stdout_file = os.path.join(test_dir, 'stdout')
    assert_equal_to_file_content(actual_stdout, expected_stdout_file)  # type: ignore

    expected_stderr_file = os.path.join(test_dir, 'stderr')
    assert_equal_to_file_content(actual_stderr, expected_stderr_file)  # type: ignore


def test_export_links():
    test_dir = os.path.join(os.path.dirname(__file__), 'test_main', 'export_links')
    input_file = os.path.join(test_dir, 'input.md')

    actual_output_dir = os.path.join(test_dir, 'actual')
    shutil.rmtree(actual_output_dir, ignore_errors=True)

    with ExitStack() as stack:
        actual_output_dir_relative = os.path.relpath(actual_output_dir, os.getcwd())
        stack.enter_context(mock.patch('sys.argv', ['', '--export-links', actual_output_dir_relative, input_file]))
        stack.enter_context(mock.patch('sys.stdout', new_callable=StringIO))
        stack.enter_context(mock.patch('sys.stderr', new_callable=StringIO))

        run()

        actual_stdout = sys.stdout.getvalue()  # type: ignore
        actual_stderr = sys.stderr.getvalue()  # type: ignore

    expected_stdout_file = os.path.join(test_dir, 'stdout')
    assert_equal_to_file_content(actual_stdout, expected_stdout_file)  # type: ignore

    expected_stderr_file = os.path.join(test_dir, 'stderr')
    if os.path.sep != '/':
        actual_stderr = actual_stderr.replace(os.path.sep, '/')  # type: ignore
    assert_equal_to_file_content(actual_stderr, expected_stderr_file)  # type: ignore

    expected_output_dir = os.path.join(test_dir, 'expected')
    files_to_compare = set(os.listdir(expected_output_dir) + os.listdir(actual_output_dir))
    (_, mismatch, errors) = filecmp.cmpfiles(expected_output_dir, actual_output_dir, files_to_compare, shallow=False)
    assert len(mismatch) == 0
    assert len(errors) == 0

    shutil.rmtree(actual_output_dir, ignore_errors=True)


def assert_equal_to_file_content(actual_str, expected_file):
    if os.environ.get('UPDATE_SNAPSHOTS'):
        if actual_str == '':
            try:
                os.remove(expected_file)
            except:
                pass
        else:
            with open(expected_file, 'w', encoding='UTF-8') as f:
                f.write(actual_str)

    try:
        with open(expected_file, 'r', encoding='UTF-8') as f:
            expected_str = f.read()
    except:
        expected_str = ''
    assert actual_str == expected_str


def test_bump_headings_ignores_fenced_code():
    body = '## Real\n\n```\n# code\n## code2\n```\n\n### Also real'
    assert _bump_headings(body) == '### Real\n\n```\n# code\n## code2\n```\n\n#### Also real'


def test_bump_headings_ignores_hashtags():
    body = '#hashtag\n\n## Real heading'
    assert _bump_headings(body) == '#hashtag\n\n### Real heading'


def test_bump_headings_handles_setext():
    body = 'Title\n=====\n\nSub\n---'
    assert _bump_headings(body) == '## Title\n\n### Sub'


def test_bump_headings_caps_at_level_six():
    assert _bump_headings('##### Five') == '###### Five'
    assert _bump_headings('###### Six') == '###### Six'


@pytest.mark.parametrize('filename,expected', [
    ('recipe.md', 'recipe'),
    ('/tmp/dir.v1/recipe', '/tmp/dir.v1/recipe_links'),
    ('/tmp/dir.v1/recipe.md', '/tmp/dir.v1/recipe'),
])
def test_default_export_folder(filename, expected):
    assert _default_export_folder(filename) == expected


def test_export_filename_deduplicates_same_basename():
    recipe = Recipe(title='Sauce')
    url = URL('https://example.com/recipes/sauce.md')
    used = set()

    first = _export_filename('out', url, recipe, used)
    second = _export_filename('out', url, recipe, used)

    assert first == os.path.join('out', 'sauce.md')
    assert second == os.path.join('out', 'sauce_1.md')


def test_export_filename_falls_back_to_title_for_trailing_slash():
    recipe = Recipe(title='My Sauce!')
    filename = _export_filename('out', URL('https://example.com/recipes/'), recipe, set())

    assert filename == os.path.join('out', 'MySauce.md')


def test_round_type():
    assert _round_type('no') is None
    assert _round_type('NO') is None
    assert _round_type('2') == 2
    with pytest.raises(ValueError):
        _round_type('foo')


def test_round_argparse_error_names_converter(tmp_path, capsys):
    input_file = tmp_path / 'recipe.md'
    input_file.write_text('# Title\n\n---\n\n- *1* egg\n', encoding='UTF-8')

    with pytest.raises(SystemExit):
        parser.parse_args(['-r', 'foo', str(input_file)])

    err = capsys.readouterr().err
    assert 'invalid _round_type value' in err
    assert '<lambda>' not in err


def test_yield_completer_writes_errors_to_stderr(capsys):
    parsed_args = mock.Mock()
    parsed_args.file.read.side_effect = RuntimeError('boom')

    result = _yield_completer('', None, None, parsed_args)

    assert result == []
    captured = capsys.readouterr()
    assert captured.out == ''
    assert 'boom' in captured.err


def test_flatten_deduplicates_instructions(monkeypatch):
    linked = Ingredient(
        name='Sauce',
        amount=Amount(factor=Decimal('2'), unit='servings'),
        link='./sauce.md',
    )
    linked_recipe = Recipe(title='Sauce', instructions='## Make it\n\nStir.')
    main_recipe = Recipe(
        title='Main',
        ingredients=[linked, linked],
        instructions='## Serve\n\nEat.',
    )

    monkeypatch.setattr(
        'recipemd.cli.main._get_linked_recipes',
        lambda *args, **kwargs: ([linked, linked], {linked: linked_recipe}),
    )

    result = _get_flattened_recipe(
        main_recipe, recipe_url=URL('https://example.com/main.md'), parser=RecipeParser()
    )

    assert result.instructions.count('Stir.') == 1


def test_invalid_utf8(tmp_path):
    input_file = tmp_path / 'recipe.md'
    input_file.write_bytes(b'# Title\n\n---\n\n- \xff\xfe egg\n')

    with ExitStack() as stack:
        stack.enter_context(mock.patch('sys.argv', ['', str(input_file)]))
        stack.enter_context(mock.patch('sys.stdout', new_callable=StringIO))
        stack.enter_context(mock.patch('sys.stderr', new_callable=StringIO))
        with pytest.raises(Exit):
            run()
        actual_stderr = sys.stderr.getvalue()  # type: ignore

    assert actual_stderr.startswith('Error: ')
    assert 'Traceback' not in actual_stderr
