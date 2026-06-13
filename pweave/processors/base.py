# Processors that execute code from code chunks
import sys
import re
import os
import io
import copy
from ..config import rcParams
import pickle

class PwebProcessorBase(object):
    """Processors run code from parsed Pweave documents. This is an abstract base
    class for specific implementations"""

    def __init__(self, parsed, kernel, source, docmode,
                       figdir, outdir):
        self.parsed = parsed
        self.source = source
        self.documentationmode = docmode
        self.figdir = figdir
        self.outdir = outdir
        self.executed = []

        self.cwd = os.path.dirname(os.path.abspath(source))
        self.basename = os.path.basename(os.path.abspath(source)).split(".")[0]
        self.pending_code = ""  # Used for multichunk splits

    def run(self):
        # Create directory for figures
        self.ensureDirectoryExists(self.getFigDirectory())
        # Documentation mode uses results from previous  executions
        # so that compilation is fast if you only work on doc chunks
        if self.documentationmode:
            success = self._getoldresults()
            if success:
                print("Restoring cached results")
                return
            else:
                sys.stderr.write(
                    "DOCUMENTATION MODE ERROR:\nCan't find stored results, running the code and caching results for the next documentation mode run\n")
                rcParams["storeresults"] = True

        self.executed = []

        # Term chunk returns a list of dicts, this flattens the results
        for chunk in self.parsed:
            res = self._runcode(chunk)
            if isinstance(res, list):
                self.executed = self.executed + res
            else:
                self.executed.append(res)


        self.isexecuted = True
        if rcParams["storeresults"]:
            self.store(self.executed)
        self.close()

    def close(self):
        pass

    def ensureDirectoryExists(self, figdir):
        if not os.path.isdir(figdir):
            os.makedirs(figdir)

    def getresults(self):
        #flattened = list(itertools.chain.from_iterable(self.executed))
        return copy.deepcopy(self.executed)

    def store(self, data):
        """Cache the results"""
        cachedir = os.path.join(self.cwd, rcParams["cachedir"])
        self.ensureDirectoryExists(cachedir)

        name = cachedir + "/" + self.basename + ".pkl"
        with open(name, 'wb') as f:
            pickle.dump(data, f, pickle.HIGHEST_PROTOCOL)

    def restore(self):
        """Restore results from cache"""
        cachedir = os.path.join(self.cwd, rcParams["cachedir"])
        name = cachedir + "/" + self.basename + ".pkl"

        if os.path.exists(name):
            with open(name, 'rb') as f:
                self._oldresults = pickle.load(f)
            return True
        else:
            return False

    def _runcode(self, chunk):
        """Execute code from a code chunk based on options"""
        if chunk['type'] not in ('doc', 'code'):
            return chunk

        if chunk['type'] == 'code':
            self._apply_defaults(chunk)

        self._load_source(chunk)

        if chunk['type'] == 'doc':
            chunk['content'] = self.loadinline(chunk['content'])
            return chunk

        return self._execute_code_chunk(chunk)

    def _apply_defaults(self, chunk):
        """Merge default options into chunk options"""
        defaults = rcParams["chunk"]["defaultoptions"].copy()
        defaults.update(chunk["options"])
        chunk.update(defaults)
        # This is a bit redundant,
        # it is added afterwards to support adding options as
        # metadata to notebooks
        chunk["options"] = defaults

    def _load_source(self, chunk):
        """Load content from external source file or object if specified"""
        if 'source' not in chunk:
            return
        source_path = os.path.join(self.cwd, chunk['source'])
        if os.path.isfile(source_path):
            with io.open(source_path, "r", encoding='utf-8') as f:
                chunk["content"] = "\n" + f.read().rstrip() + "\n" + chunk['content']
        else:
            source = chunk["source"]
            chunk_text = chunk["content"]
            module_text = self.loadstring(
                "import inspect\nprint(inspect.getsource(%s))" % source)
            chunk["content"] = module_text[0]["text"].rstrip()
            if chunk_text.strip() != "":
                chunk["content"] += "\n" + chunk_text

    def _execute_code_chunk(self, chunk):
        """Execute a code chunk and return result(s)"""
        sys.stdout.write("Processing chunk %(number)s named %(name)s from line %(start_line)s\n" % chunk)

        old_content = self._handle_pending_code(chunk)
        if old_content is False:
            return chunk

        if not chunk['evaluate']:
            chunk['result'] = ''
            return chunk

        self.pre_run_hook(chunk)

        if chunk['term']:
            return self._run_term_mode(chunk)

        chunk['result'] = self.loadstring(chunk['content'], chunk=chunk)
        self._save_figures(chunk)

        if old_content is not None:
            chunk['content'] = old_content

        self.post_run_hook(chunk)
        return chunk

    def _handle_pending_code(self, chunk):
        """Handle incomplete chunk buffering.

        Returns False if chunk was buffered, None if no pending code,
        or the original content string if pending code was prepended.
        """
        if not chunk["complete"]:
            self.pending_code += chunk["content"]
            chunk['result'] = ''
            return False
        if self.pending_code != "":
            old_content = chunk["content"]
            chunk["content"] = self.pending_code + old_content
            self.pending_code = ""
            return old_content
        return None

    def _run_term_mode(self, chunk):
        """Execute chunk in terminal emulation mode, returning list of chunks"""
        chunks = []
        sources, results = self.loadterm(chunk['content'], chunk=chunk)
        content = ""
        for i in range(len(sources)):
            if len(results[i]) == 0:
                content += sources[i]
            else:
                new_chunk = chunk.copy()
                new_chunk["content"] = content + sources[i].rstrip()
                content = ""
                new_chunk["result"] = results[i]
                chunks.append(new_chunk)

        if len(content) > 0:
            new_chunk = chunk.copy()
            new_chunk["content"] = content
            new_chunk["result"] = ""
            chunks.append(new_chunk)

        return chunks

    def _save_figures(self, chunk):
        """Save figures from chunk if fig option is set"""
        if chunk['fig']:
            chunk['figure'] = self.savefigs(chunk)

    def post_run_hook(self, chunk):
        pass

    def pre_run_hook(self, chunk):
        pass

    def init_matplotlib(self):
        pass

    def savefigs(self, chunk):
        pass

    def getFigDirectory(self):
        return os.path.join(self.outdir, self.figdir)

    def _getoldresults(self):
        """Get the results of previous run for documentation mode"""

        success = self.restore()
        if not success:
            return False

        executed = []

        n = len(self.parsed)

        for i in range(n):
            chunk = self.parsed[i]
            if chunk['type'] != "code":
                executed.append(self._hideinline(chunk.copy()))
            else:
                chunks = [c for c in self._oldresults if c["number"] == i and c["type"] == "code"]
                executed = executed + chunks

        self.executed = executed
        return True

    def load_shell(self, chunk):
        pass

    def loadstring(self, code, chunk=None):
        pass

    def loadterm(self, code_string, chunk=None):
        pass

    def load_inline_string(self, code_string):
        pass

    def loadinline(self, content):
        """Evaluate code from doc chunks using ERB markup"""
        # Flags don't work with ironpython
        splitted = re.split('(<%[\w\s\W]*?%>)', content)  # , flags = re.S)
        # No inline code
        if len(splitted) < 2:
            return content

        n = len(splitted)

        for i in range(n):
            elem = splitted[i]
            if not elem.startswith('<%'):
                continue
            if elem.startswith('<%='):
                code_str = elem.replace('<%=', '').replace('%>', '').lstrip()
                result = self.load_inline_string(code_str).strip()
                splitted[i] = result
                continue
            if elem.startswith('<%'):
                code_str = elem.replace('<%', '').replace('%>', '').lstrip()
                result = self.load_inline_string(code_str).strip()
                splitted[i] = result
        return ''.join(splitted)

    def add_echo(self, code_str):
        return 'print(%s),' % code_str

    def _hideinline(self, chunk):
        """Hide inline code in doc mode"""
        splitted = re.split('<%[\w\s\W]*?%>', chunk['content'])
        chunk['content'] = ''.join(splitted)
        return chunk

class ProtectStdStreams(object):
    def __init__(self, obj=None):
        self.__obj = obj

    def __enter__(self):
        self.__stdout = sys.stdout
        self.__stderr = sys.stderr
        self.__stdin = sys.stdin
        self.__displayhook = sys.displayhook
        return self.__obj

    def __exit__(self, type, value, traceback):
        sys.stdout = self.__stdout
        sys.stderr = self.__stderr
        sys.stdin = self.__stdin
        sys.displayhook = self.__displayhook
