

* Find a better arrangement for the schema updates rather than in situ with the code.
* Consolidate business logic around which data in the database is used for what, ie., so every query doesn't have it's own recapitulation of all the "which images do I use" logic.
* Put all commands in an invoke setup.




# New todo on 2026-04-28

* Consolidation of filtering logic: Any time we're filtering images or files or anything else, let's 
    - Put all that logic in one place.
    - Give it a name which references a query or function or both.
* Split the ingestion phase, analysis phase, and image gen phase into three
* Maybe make some of the data in the db tables versioned, with default version being the latest.




# Things to check:

* Make sure all filtering logic is consolidated.
* Make sure the image metadata table is not altered after the ingestion phase.