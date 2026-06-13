# Pweave readers
import re
import copy
import json
import io
from subprocess import Popen, PIPE
import os
from urllib import request, parse


def read_file_or_url(source):
    """Read content from a file path or URL."""
    parsed_url = parse.urlparse(source)
    if parsed_url.scheme in ("http", "https"):
        try:
            r = request.urlopen(source)
            contents = r.read().decode("utf-8")
            r.close()
        except (request.URLError, ValueError) as e:
            raise IOError("Failed to fetch URL '%s': %s" % (source, e))
    else:
        try:
            with io.open(source, "r", encoding="utf-8") as f:
                contents = f.read()
        except FileNotFoundError:
            raise FileNotFoundError("Input file not found: '%s'" % source)
    return contents


def _parse_option_string(optstring):
    """Parse a chunk option string into a dictionary.

    Shared logic used by both PwebReader and PwebScriptReader.
    """
    # Aliases for False and True to conform with Sweave syntax
    FALSE = False
    TRUE = True

    if not optstring.strip():
        return {"option_string": ""}

    # First option can be a name/label
    if optstring.split(",")[0].find("=") == -1:
        splitted = optstring.split(",")
        splitted[0] = 'name = "%s"' % splitted[0]
        optstring = ",".join(splitted)

    opt_scope = {"__builtins__": {}, "FALSE": False, "TRUE": True, "True": True, "False": False}
    try:
        exec("chunkoptions = dict(" + optstring + ")", opt_scope)
    except SyntaxError as e:
        raise ValueError(
            "Invalid chunk option syntax: %s\n  Error: %s" % (optstring, e)
        )
    except (NameError, TypeError) as e:
        raise ValueError(
            "Invalid chunk option value: %s\n  Error: %s" % (optstring, e)
        )
    chunkoptions = opt_scope["chunkoptions"]
    chunkoptions["option_string"] = optstring

    if "label" in chunkoptions:
        chunkoptions["name"] = chunkoptions["label"]

    return chunkoptions


class PwebReaderBase(object):
    """Base class for all Pweave readers.

    Provides shared initialization, option parsing, chunk construction
    helpers, and parse state management. Subclasses only need to implement
    their own regex matching logic and parse loop.
    """

    def __init__(self, file=None, string=None):
        self.source = file
        if file is not None:
            self.rawtext = read_file_or_url(self.source)
        else:
            self.rawtext = string
        self.state = "doc"  # Default initial state; subclasses may override

    def getparsed(self):
        return copy.deepcopy(self.parsed)

    def count_emptylines(self, line):
        """Counts empty lines for parser, the result is stored in self.n_emptylines"""
        if line.strip() == "":
            self.n_emptylines += 1
        else:
            self.n_emptylines = 0

    def _init_parse_state(self):
        """Initialize common parse state. Returns a dict of state variables."""
        self.n_emptylines = 0
        self.lineNo = 0
        return {
            "read": "",
            "chunks": [],
            "codeN": 1,
            "docN": 1,
            "opts": {"option_string": ""},
        }

    def _make_doc_chunk(self, content, number, start_line=None):
        """Create a documentation chunk dict."""
        chunk = {"type": "doc", "content": content, "number": number}
        if start_line is not None:
            chunk["start_line"] = start_line
        return chunk

    def _make_code_chunk(self, content, number, options, start_line=None):
        """Create a code chunk dict."""
        chunk = {
            "type": "code",
            "content": "\n" + content.rstrip(),
            "number": number,
            "options": options,
        }
        if start_line is not None:
            chunk["start_line"] = start_line
        return chunk

    def _finalize_parse(self, chunks, read, opts, codeN, docN, start_line=None):
        """Handle the last chunk after the parse loop completes."""
        if self.state == "code":
            chunks.append(self._make_code_chunk(read, codeN, opts, start_line))
        if self.state == "doc":
            chunks.append(self._make_doc_chunk(read, docN, start_line))
        self.parsed = chunks

    def parse(self):
        raise NotImplementedError


class PwebReader(PwebReaderBase):
    """Reads and parses Pweb documents in noweb format"""

    # regex that matches beginning of code block
    code_begin = r"^<<(.*?)>>=\s*$"
    doc_begin = r"^@$"

    def codestart(self, line):
        if not re.match(self.code_begin, line):
            return False, True
        else:
            return True, True

    def docstart(self, line):
        if not re.match(self.doc_begin, line.strip()):
            return False, True
        else:
            return True, True

    def parse(self):
        lines = self.rawtext.splitlines()
        s = self._init_parse_state()

        for line in lines:
            self.lineNo += 1
            (code_starts, skip) = self.codestart(line)
            if code_starts and self.state != "code":
                self.state = "code"
                s["opts"] = self.getoptions(line)
                s["chunks"].append(self._make_doc_chunk(s["read"], s["docN"], self.lineNo))
                s["docN"] += 1
                s["read"] = ""
                if skip:
                    continue

            (doc_starts, skip) = self.docstart(line)
            if doc_starts and self.state == "code":
                self.state = "doc"
                if s["read"].strip() != "" or "source" in s["opts"]:
                    s["chunks"].append(self._make_code_chunk(s["read"], s["codeN"], s["opts"], self.lineNo))
                s["codeN"] += 1
                s["read"] = ""
                if skip:
                    continue

            if self.state == "doc":
                if hasattr(self, "strip_comments"):
                    line = self.strip_comments(line)

            s["read"] += line + "\n"
            self.count_emptylines(line)

        self._finalize_parse(s["chunks"], s["read"], s["opts"], s["codeN"], s["docN"], self.lineNo)

    def getoptions(self, line):
        optstring = re.findall(self.code_begin, line)[0]
        return _parse_option_string(optstring)


class PwebMarkdownReader(PwebReader):

    def __init__(self, file=None, string=None):
        PwebReader.__init__(self, file, string)
        self.code_begin = r"^[`~]{3,}(?:\{|\{\.|)python(?:;|,|)\s*(.*?)(?:\}|\s*)$"
        self.doc_begin = r"^(`|~){3,}\s*$"


class PwebScriptReader(PwebReaderBase):
    """Read scripts to Pweave"""

    doc_line = r"(^#'.*)|(^#%%.*)|(^# %%.*)"
    doc_start = r"(^#')|(^#%%)|(^# %%)"

    opt_line = r"(^#\+.*$)|(^#%%\+.*$)|(^# %%\+.*$)"
    opt_start = r"(^#\+)|(^#%%\+)|(^# %%\+)"

    def __init__(self, file=None, string=None):
        super().__init__(file, string)
        self.state = "code"  # Script reader starts in code state

    def parse(self):
        lines = self.rawtext.splitlines()
        s = self._init_parse_state()
        start_line = 1

        for line in lines:
            self.lineNo += 1
            if re.match(self.doc_line, line) and not re.match(self.opt_line, line):
                line = re.sub(self.doc_start, "", line, 1)
                if line.startswith(" "):
                    line = line.replace(" ", "", 1)
                if self.state == "code" and s["read"].strip() != "":
                    s["chunks"].append(self._make_code_chunk(s["read"], s["codeN"], s["opts"], start_line))
                    s["codeN"] += 1
                    s["read"] = ""
                    start_line = self.lineNo
                self.state = "doc"
            elif re.match(self.opt_line, line):
                start_line = self.lineNo
                if self.state == "code" and s["read"].strip() != "":
                    s["chunks"].append(self._make_code_chunk(s["read"], s["codeN"], s["opts"], start_line))
                    s["read"] = ""
                    s["codeN"] += 1
                if self.state == "doc" and s["read"].strip() != "":
                    content = s["read"]
                    if s["docN"] > 1:
                        content = "\n" + content
                    s["chunks"].append(self._make_doc_chunk(content, s["docN"], start_line))
                    s["read"] = ""
                    s["docN"] += 1
                s["opts"] = self.getoptions(line)
                self.state = "code"
                continue
            elif self.state == "doc" and line.strip() != "" and s["read"].strip() != "":
                self.state = "code"
                content = s["read"]
                if s["docN"] > 1:
                    content = "\n" + content
                s["chunks"].append(self._make_doc_chunk(content, s["docN"], start_line))
                s["opts"] = {"option_string": ""}
                start_line = self.lineNo
                s["read"] = ""
                s["docN"] += 1

            s["read"] += line + "\n"
            self.count_emptylines(line)

        self._finalize_parse(s["chunks"], s["read"], s["opts"], s["codeN"], s["docN"], start_line)

    def getoptions(self, line):
        optstring = re.sub(self.opt_start, "", line, 1)
        return _parse_option_string(optstring)


class PwebNBReader(PwebReaderBase):
    """Read IPython notebooks"""

    def __init__(self, file=None, string=None):
        self.source = file
        self.parsed = []
        if file is None:
            raise ValueError("PwebNBReader requires a file path")
        with io.open(file, encoding="utf-8") as f:
            self.NB = json.loads(f.read())

    def parse(self):
        docN = 1
        codeN = 1
        doc = self.NB["worksheets"][0]["cells"]

        for cell in doc:
            if cell["cell_type"] == "code":
                self.parsed.append(
                    {"type": "code", "content": "\n" + "".join(cell["input"]), "options": {}, "number": codeN})
                codeN += 1
            else:
                self.parsed.append(
                    {"type": "doc", "content": "\n" + "".join(cell["source"]), "options": {}, "number": docN})
                docN += 1


class PwebReaders(object):
    """Lists available input formats"""
    formats = {"noweb": {"class": PwebReader,
                         "description": "Noweb document"},
               "script": {"class": PwebScriptReader,
                          "description": "Python script with roxygen markup"},
               "markdown": {"class": PwebMarkdownReader,
                            "description": "Markdown document"},
               "notebook": {"class": PwebNBReader,
                            "description": "IPython notebook"}}

    # Explicit extension-to-reader mapping for robust guessing
    _extension_map = {
        ".pmd": "markdown",
        ".mdw": "noweb",
        ".texw": "noweb",
        ".rstw": "noweb",
        ".htmlw": "noweb",
        ".pnw": "noweb",
        ".ipynb": "notebook",
    }

    @classmethod
    def guess_reader(cls, filename):
        """Returns reader based on file extension"""
        _, ext = os.path.splitext(filename)
        ext = ext.lower()

        if ext in cls._extension_map:
            return cls.get_reader(cls._extension_map[ext])

        # Script reader is the default, because it should be
        # able to read .py, .jl, .R etc Jupyter supported formats
        return cls.get_reader("script")

    @classmethod
    def get_reader(cls, informat):
        """Get a reader based on reader name"""
        return cls.formats[informat]["class"]

    @classmethod
    def shortformats(cls):
        fmtstring = ""
        names = list(cls.formats.keys())
        n = len(names)
        for i in range(n):
            fmtstring += " %s" % (names[i])
            if i < (n - 1):
                fmtstring += ","

        return fmtstring

    @classmethod
    def getformats(cls):
        fmtstring = ""
        for format in sorted(cls.formats):
            fmtstring += "* %s:\n   %s\n" % (format, cls.formats[format]["description"])
        return fmtstring

    @classmethod
    def listformats(cls):
        print("\nPweave supported input formats:\n")
        print(cls.getformats())
        print("More info: http://mpastell.com/pweave/ \n")


class PwebConverterBase(object):
    """Base class for format converters"""

    def __init__(self, file=None, informat="script", outformat="noweb", pandoc_args=None):
        self.informat = informat
        self.outformat = outformat
        self.doc = PwebReaders.formats[informat]["class"](file)
        self.pandoc_args = pandoc_args
        if self.informat == self.outformat:
            self.basename = re.split(r"\.+[^\.]+$", file)[0] + "_converted"
        else:
            self.basename = re.split(r"\.+[^\.]+$", file)[0]
        self.doc.parse()

    def _run_pandoc(self, content, encoding="utf-8"):
        """Run pandoc on content if pandoc_args is set. Returns converted content."""
        if self.pandoc_args is None:
            return content
        try:
            pandoc = Popen(
                ["pandoc"] + self.pandoc_args.split(),
                stdin=PIPE, stdout=PIPE
            )
        except FileNotFoundError:
            raise FileNotFoundError(
                "pandoc not found. Install pandoc to use document conversion."
            )
        if isinstance(content, str):
            content = content.encode(encoding)
        output = pandoc.communicate(content)[0]
        if isinstance(output, bytes):
            output = output.decode(encoding)
        return output.replace("\r", "") + "\n"

    def format_docchunk(self, content):
        raise NotImplementedError

    def write(self):
        file = self.basename + self.ext
        with open(file, "w") as f:
            f.write(self.converted)
        print("Output written to " + file)

    def convert(self):
        raise NotImplementedError


class PwebConvert(PwebConverterBase):
    """Convert from one input format to another"""

    def __init__(self, file=None, informat="script", outformat="noweb", pandoc_args=None):
        if outformat == "noweb":
            self.ext = ".Pnw"
        elif outformat == "script":
            self.ext = ".py"
        super().__init__(file, informat, outformat, pandoc_args)

    def format_docchunk(self, content):
        """Format doc chunks for output"""
        content = self._run_pandoc(content)

        if self.outformat == "noweb":
            return content
        if self.outformat == "script":
            lines = content.splitlines()
            flines = [("#' " + x) for x in lines]
            return "\n".join(flines)

    def convert(self):
        output = []

        if self.outformat == "noweb":
            code = "<<%s>>=%s\n@\n"
        if self.outformat == "script":
            code = "#+ %s\n%s\n"

        for chunk in self.doc.parsed:
            if chunk["type"] == "doc":
                output.append(self.format_docchunk(chunk["content"]))
            if chunk["type"] == "code":
                optstring = chunk["options"]["option_string"]
                output.append(code % (optstring, chunk["content"]))

        self.converted = "\n".join(output)


class PwebNBConvert(PwebConverterBase):
    """Convert to IPython Notebook"""

    def __init__(self, file=None, informat="script", outformat="noweb", pandoc_args=None):
        self.ext = ".ipynb"
        super().__init__(file, informat, outformat, pandoc_args)

    def format_docchunk(self, content):
        """Format doc chunks for output.

        If self.pandoc_args is None, the docchunk will not be converted.
        """
        return self._run_pandoc(content)

    def convert(self):
        from nbformat.v3 import (new_notebook, new_worksheet,
                                     new_code_cell, new_text_cell,
                                     writes_json)
        ws = new_worksheet()

        for chunk in self.doc.parsed:
            if chunk["type"] == "doc":
                # TODO: this relies on pandoc converting into
                # markdown
                fmt = u"markdown"
                doc = self.format_docchunk(chunk["content"])
                ws.cells.append(new_text_cell(fmt, source=doc))
            if chunk["type"] == "code":
                lang = u"python"
                code = chunk["content"]
                ws.cells.append(new_code_cell(input=code, language=lang))

        NB = new_notebook(name="Pweaved ipython notebook",
                          worksheets=[ws])

        self.converted = writes_json(NB)


class PwebConverters(object):
    """Lists available input / output formats"""
    formats = {"noweb": {"class": PwebConvert,
                         "description": "Noweb document"},
               "script": {"class": PwebConvert,
                          "description": "Script format"},
               "notebook": {"class": PwebNBConvert,
                            "description": "IPython notebook"}}

    @classmethod
    def shortformats(cls):
        fmtstring = ""
        names = list(cls.formats.keys())
        n = len(names)
        for i in range(n):
            fmtstring += " %s" % (names[i])
            if i < (n - 1):
                fmtstring += ","

        return fmtstring

    @classmethod
    def getformats(cls):
        fmtstring = ""
        for format in sorted(cls.formats):
            fmtstring += "* %s:\n   %s\n" % (format, cls.formats[format]["description"])
        return fmtstring

    @classmethod
    def listformats(cls):
        print("\nPweave supported conversion formats:\n")
        print(cls.getformats())
