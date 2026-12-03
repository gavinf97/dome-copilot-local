"""A paper's details and its open text, from public services that need no key.

`resolve.resolve` turns a DOI, PMID or PMCID into the publication details. `fulltext.open_text`
gives the open text in memory, and `fulltext.fetch` saves it with the supplementary documents, as
the agent skill's fetch_fulltext.py does. The skill scripts call these when the package is
installed. `openaccess` says under which licence a paper is open, and downloads its open PDF in
memory for the local server.
"""
