"""Reading what files say about themselves, without interpreting their text.

``embedded`` reads the metadata a file carries (Office core properties, PDF info, e-mail headers).
``text`` extracts the whole text of a file and caches it by content id. ``formats`` holds the
readers, and ``process`` the separate process they run in.
"""
