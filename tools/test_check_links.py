"""Exercise the checker as CI runs it, in isolated document trees."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CHECKER = Path(__file__).resolve().with_name('check_links.py')


class LinkTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')

    def check(self, *expected):
        result = subprocess.run([sys.executable, str(CHECKER)], cwd=self.root,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, int(bool(expected)), result.stderr)
        self.assertEqual(result.stderr.splitlines(), list(expected))

    def test_relative_links(self):
        self.write('spec/guide.md', '# What is `ADL` (1.0)?\n## Tool\n## Tool\n')
        self.write('examples/demo.yaml', 'demo: true')
        self.write('spec/index.md', '''Title
=====
[here](#title) [`guide`](./guide.md#what-is-adl-10 "Guide")
[duplicate](guide.md#tool-1) [directory](../examples/)
[example](../examples/demo.yaml)
''')
        self.check()

    def test_reports_all_missing_files(self):
        self.write('spec/index.md', '\n[a](gone.md#title) and ![b](image.png)\n[c](../c.md)')
        self.check('spec/index.md:2: gone.md#title: missing file',
                   'spec/index.md:2: image.png: missing file',
                   'spec/index.md:3: ../c.md: missing file')

    def test_missing_headings(self):
        self.write('guide.md', '# Here\n[local](#there)\n[other](other.md#here)')
        self.write('other.md', '# There\n```\n# Here\n```')
        self.check('guide.md:2: #there: missing heading',
                   'guide.md:3: other.md#here: missing heading')

    def test_code_and_comments(self):
        self.write('index.md', '''`[x](a)` and `` ` [x](b) ` ``
````markdown
```
[x](c)
````
  ~~~
[x](d)
  ~~~

    [x](e)
<!-- [x](f)
[x](g) --> [`real`](missing.md)
''')
        self.check('index.md:12: missing.md: missing file')

    def test_external_and_escaped_links(self):
        self.write('index.md', r'''[web](https://example.org/#missing)
[email](mailto:me@example.org) [cdn](//example.org/file)
\[literal](missing.md)
''')
        self.check()

    def test_encoded_paths_and_reference_definitions(self):
        self.write('a (b).md', '# Café')
        self.write('index.md', '''[x](a%20(b).md?view=1#caf%C3%A9)
[y](<a (b).md>) [see][ref]

[ref]: absent.md "Reference"
''')
        self.check('index.md:4: absent.md: missing file')

    def test_ignores_metadata(self):
        for directory in ('.git', '.polis'):
            self.write(f'{directory}/note.md', '[x](absent.md)')
        self.check()


if __name__ == '__main__':
    unittest.main()
