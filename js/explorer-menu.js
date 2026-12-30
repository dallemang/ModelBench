/**
 * The Explorer's pop-up menu. It closes on a choice, a click elsewhere, or Escape.
 */

let menu = null;

export function closeMenu() {
  menu?.remove();
  menu = null;
}

/**
 * @param {{x: number, y: number}} at - where to open it, in window coordinates
 * @param {string} title
 * @param {{label: string, detail?: string, disabled?: boolean, section?: string, action: function}[]} entries
 *   `section` starts a new section with this heading ("" for just a line)
 */
export function openMenu(at, title, entries) {
  closeMenu();
  menu = document.createElement('div');
  menu.id = 'explorer-menu';
  menu.setAttribute('role', 'menu');

  const heading = document.createElement('div');
  heading.className = 'explorer-menu-title';
  heading.textContent = title;
  menu.append(heading);

  entries.forEach(entry => {
    if (entry.section !== undefined) {
      const section = document.createElement('div');
      section.className = 'explorer-menu-section';
      section.textContent = entry.section;
      menu.append(section);
    }
    const button = document.createElement('button');
    button.setAttribute('role', 'menuitem');
    button.textContent = entry.label;
    button.title = entry.detail || '';
    button.disabled = !!entry.disabled;
    button.addEventListener('click', () => {
      closeMenu();
      entry.action();
    });
    menu.append(button);
  });

  document.body.append(menu);
  const { width, height } = menu.getBoundingClientRect();
  menu.style.left = Math.max(4, Math.min(at.x, window.innerWidth - width - 4)) + 'px';
  menu.style.top = Math.max(4, Math.min(at.y, window.innerHeight - height - 4)) + 'px';
  menu.querySelector('button:enabled')?.focus({ preventScroll: true });
}

// Capturing, because Cytoscape stops some of these events from reaching the document
window.addEventListener('mousedown', event => { if (menu && !menu.contains(event.target)) closeMenu(); }, true);
window.addEventListener('wheel', event => { if (menu && !menu.contains(event.target)) closeMenu(); }, true);
window.addEventListener('blur', closeMenu);
window.addEventListener('contextmenu', event => { if (menu?.contains(event.target)) event.preventDefault(); });
window.addEventListener('keydown', event => {
  if (!menu) return;
  if (event.key === 'Escape') {
    closeMenu();
  } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault();
    const buttons = [...menu.querySelectorAll('button:enabled')];
    const step = event.key === 'ArrowDown' ? 1 : -1;
    buttons.at((buttons.indexOf(document.activeElement) + step) % buttons.length)?.focus();
  }
});
