// Directus hook extension for rename_requests.
//
// Flow "exec" operations run inside isolated-vm and receive only `data`
// (no services / getSchema), so they cannot touch the database. A hook gets
// the real services, so the logic lives here instead.
//
// 1. On create: force status=pending, snapshot current_title from items,
//    clear decision fields (the viewer token may only create rows, so the
//    client could otherwise send status=approved).
// 2. On update: when status becomes approved, copy requested_title to
//    items.title; stamp decided_at / decided_by. Idempotent.

export default function registerHooks({ filter, action }, { services, getSchema, logger }) {
  const { ItemsService } = services;

  const getKeys = (meta) => {
    if (!meta) return [];
    if (Array.isArray(meta.keys)) return meta.keys;
    if (meta.key != null) return [meta.key];
    return [];
  };

  filter('rename_requests.items.create', async (payload) => {
    if (!payload || typeof payload !== 'object') return payload;
    const out = { ...payload, status: 'pending', decided_at: null, decided_by: null };
    if (out.item != null) {
      try {
        const schema = await getSchema();
        const itemsService = new ItemsService('items', { schema });
        const it = await itemsService.readOne(out.item, { fields: ['id', 'title'] });
        if (it) out.current_title = it.title || '';
      } catch (err) {
        logger.warn(`[rename-hooks] could not read item ${out.item}: ${err.message}`);
      }
    }
    return out;
  });

  action('rename_requests.items.update', async (meta, context) => {
    const keys = getKeys(meta);
    if (!keys.length) return;
    const userId = context?.accountability?.user ?? meta?.accountability?.user ?? null;
    let schema;
    try {
      schema = await getSchema();
    } catch (err) {
      logger.error(`[rename-hooks] getSchema failed: ${err.message}`);
      return;
    }
    const reqService = new ItemsService('rename_requests', { schema });
    const itemsService = new ItemsService('items', { schema });

    for (const key of keys) {
      let req;
      try {
        req = await reqService.readOne(key);
      } catch (err) {
        logger.warn(`[rename-hooks] read request ${key} failed: ${err.message}`);
        continue;
      }
      if (!req) continue;
      if (req.status !== 'approved' && req.status !== 'rejected') continue;
      if (req.decided_at) continue;

      if (req.status === 'approved' && req.requested_title && req.item != null) {
        try {
          const it = await itemsService.readOne(req.item, { fields: ['id', 'title'] });
          if (it && it.title !== req.requested_title) {
            await itemsService.updateOne(req.item, { title: req.requested_title });
          }
        } catch (err) {
          logger.warn(`[rename-hooks] rename item ${req.item} failed: ${err.message}`);
        }
      }
      try {
        await reqService.updateOne(key, {
          decided_at: new Date().toISOString(),
          decided_by: userId,
        });
      } catch (err) {
        logger.warn(`[rename-hooks] stamp decision on ${key} failed: ${err.message}`);
      }
    }
  });
}
