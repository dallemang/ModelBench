/**
 * Watching a loaded folder for changes to its view files (*.view.ttl).
 *
 * "Load directory..." hands the page copies of the files. In Chrome and Edge, dropping a
 * folder on the page hands over the folder itself, which stays readable while the page is
 * open. There is no change event for it, so the folder is polled.
 */

const RDF_EXTENSIONS = ['.ttl', '.owl', '.rdf', '.n3', '.nt'];
const POLL_MS = 1000;

const watchers = new Map();  // folder name -> function that stops watching it

export function isRdfFile(name) {
  return RDF_EXTENSIONS.some(ext => name.toLowerCase().endsWith(ext));
}

// Same rule as is_view_file in main.py
function isViewFile(name) {
  return RDF_EXTENSIONS.some(ext => name.toLowerCase().endsWith('.view' + ext));
}

/**
 * All files in a folder and its subfolders, except hidden subfolders such as .git.
 * Paths start with the folder's own name, as they do in a directory upload.
 */
async function listFiles(folder, path = folder.name) {
  const found = [];
  for await (const entry of folder.values()) {
    const entryPath = `${path}/${entry.name}`;
    if (entry.kind === 'file') {
      found.push({ path: entryPath, name: entry.name, handle: entry });
    } else if (!entry.name.startsWith('.')) {
      found.push(...await listFiles(entry, entryPath));
    }
  }
  return found;
}

const stampOf = file => `${file.lastModified}/${file.size}`;

/**
 * Read a folder for loading.
 * @returns {{files: {path, file}[], total: number, stamps: Map}} its RDF files, the number
 *   of files of any kind, and the state of the view files, for watchFolder()
 */
export async function readFolder(folder) {
  const entries = await listFiles(folder);
  const files = [];
  const stamps = new Map();
  for (const { path, name, handle } of entries.filter(e => isRdfFile(e.name))) {
    const file = await handle.getFile();
    files.push({ path, file });
    if (isViewFile(name)) stamps.set(path, stampOf(file));
  }
  return { files, total: entries.length, stamps };
}

/**
 * Watch a folder's view files, starting from the state that readFolder() saw.
 * @param {function} onChange - async, gets [{path, content}], where content is null for a
 *   deleted file. If it throws, the same changes are reported again on the next check.
 */
export function watchFolder(folder, stamps, onChange) {
  watchers.get(folder.name)?.();

  let stopped = false;
  let checking = false;
  let timer = null;
  let missing = new Set();  // files gone at the last check

  async function check() {
    const seen = new Map();
    const changes = [];
    for (const { path, name, handle } of await listFiles(folder)) {
      if (!isViewFile(name)) continue;
      const file = await handle.getFile();
      seen.set(path, stampOf(file));
      if (seen.get(path) !== stamps.get(path)) {
        changes.push({ path, content: await file.text() });
      }
    }
    // Some editors save by replacing the file, so it counts as deleted only if it is
    // still gone at the next check
    const gone = [...stamps.keys()].filter(path => !seen.has(path));
    const deleted = gone.filter(path => missing.has(path));
    missing = new Set(gone);
    deleted.forEach(path => changes.push({ path, content: null }));

    if (changes.length === 0 || stopped) return;
    await onChange(changes);
    changes.forEach(({ path, content }) => {
      if (content === null) stamps.delete(path);
      else stamps.set(path, seen.get(path));
    });
  }

  async function tick() {
    clearTimeout(timer);
    if (stopped || checking || document.hidden) return;
    checking = true;
    const start = performance.now();
    try {
      await check();
    } catch (error) {
      // For example a file that was replaced while it was being read; try again next time
      console.warn(`Could not check ${folder.name} for changes:`, error);
    }
    checking = false;
    // Check big folders less often, so checking never takes more than a tenth of the time
    if (!stopped) timer = setTimeout(tick, Math.max(POLL_MS, 10 * (performance.now() - start)));
  }

  document.addEventListener('visibilitychange', tick);
  watchers.set(folder.name, () => {
    stopped = true;
    clearTimeout(timer);
    document.removeEventListener('visibilitychange', tick);
  });
  timer = setTimeout(tick, POLL_MS);
}

export function stopWatchingFolders() {
  watchers.forEach(stop => stop());
  watchers.clear();
}
