// Runs once, when the MongoDB volume is empty.
const admin = db.getSiblingDB('admin');

// Ditto: read/write on its own databases, nothing else.
admin.createUser({
  user: 'ditto',
  pwd: process.env.DITTO_DB_PASSWORD,
  roles: ['policies', 'things', 'search', 'connectivity'].flatMap((db) => [
    { role: 'readWrite', db },
    { role: 'dbAdmin', db },
  ]),
});

// The application: full access to its own collections, but the audit log can only be appended to and read.
const collection = (name, actions) => ({ resource: { db: 'mip', collection: name }, actions });
const crud = ['find', 'insert', 'update', 'remove', 'createIndex', 'listIndexes'];
admin.createRole({
  role: 'mipApplication',
  privileges: [
    ...['users', 'operations', 'definitions', 'snapshots'].map((c) => collection(c, crud)),
    collection('audit', ['find', 'insert', 'createIndex', 'listIndexes']),
  ],
  roles: [],
});
admin.createUser({ user: 'mip', pwd: process.env.MIP_DB_PASSWORD, roles: ['mipApplication'] });
