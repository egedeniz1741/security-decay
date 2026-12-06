"""The protection ledger: what the code protects, and what it stopped protecting.

``extract`` reads the app's source and gives every invariant its protection level; ``track``
keeps the best level a session has reached and reports what fell below it.
"""
