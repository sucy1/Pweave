import os
import sys


class MimeType(object):
    """Default mimetypes for input extensions"""

    def __init__(self, mimetype, file_ext):
        self.type = mimetype
        self.file_ext = file_ext


class MimeTypes(object):
    """Methods for handling mimetypes and file extensions"""

    # Supported input types
    known_types = [
        ("text/markdown", "md"),
        ("text/latex", "tex"),
        ("text/html", "html"),
        ("text/restructuredtext", "rst"),
    ]

    # Map file extensions (without dot) to mimetype tuples for exact matching
    _extension_map = {
        "md": ("text/markdown", "md"),
        "pmd": ("text/markdown", "md"),
        "mdw": ("text/markdown", "md"),
        "tex": ("text/latex", "tex"),
        "texw": ("text/latex", "tex"),
        "html": ("text/html", "html"),
        "htmlw": ("text/html", "html"),
        "htm": ("text/html", "html"),
        "rst": ("text/restructuredtext", "rst"),
        "rstw": ("text/restructuredtext", "rst"),
    }

    @classmethod
    def guess_mimetype(cls, filename):
        """Guess mimetype based on input filename using exact extension matching."""
        _, ext = os.path.splitext(filename)
        ext = ext.lower().lstrip(".")

        if ext in cls._extension_map:
            return MimeType(*cls._extension_map[ext])

        # Default to markdown
        return MimeType("text/markdown", "md")

    @classmethod
    def get_mimetype(cls, mimetype):
        """Return mimetype object based on type"""
        for known_type in cls.known_types:
            if known_type[0] == mimetype:
                return MimeType(*known_type)

        sys.stderr.write("Unsupported mimetype '%s', using markdown\n" % mimetype)
        return MimeType("text/markdown", "md")
