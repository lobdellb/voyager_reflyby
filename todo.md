

* Find a better arrangement for the schema updates rather than in situ with the code.
* Consolidate business logic around which data in the database is used for what, ie., so every query doesn't have it's own recapitulation of all the "which images do I use" logic.
* Put all commands in an invoke setup.