// The indexer and the settings UI share one catalogue of topic IDs.
const Topics = (() => {
  const names = new Map();
  let followed = [];
  let reset = false;
  try {
    const saved = JSON.parse(localStorage.getItem('preferredTopics'));
    if (Array.isArray(saved)) followed = saved;
  } catch { /* Leave other preferences usable if this entry is unreadable. */ }

  async function load() {
    const response = await fetch('heat_tracker/topics.json');
    if (!response.ok) throw new Error('Topic catalog unavailable');
    for (const { id, en } of (await response.json()).topics) names.set(id, en);
  }

  async function initSettings() {
    try {
      await load();
    } catch {
      return; // Never replace saved preferences with an empty catalogue.
    }
    const choices = document.getElementById('topicChoices');
    for (const [id, name] of names) {
      const label = document.createElement('label');
      const box = document.createElement('input');
      box.type = 'checkbox';
      box.value = id;
      box.checked = !reset && followed.includes(id);
      label.append(box, name);
      choices.append(label);
    }
    document.getElementById('topicSettings').hidden = false;
  }

  function saveSettings() {
    if (!names.size && !reset) return;
    const boxes = document.querySelectorAll('#topicChoices input:checked');
    localStorage.setItem('preferredTopics', JSON.stringify([...boxes].map(box => box.value)));
  }

  function resetSettings() {
    reset = true;
    document.querySelectorAll('#topicChoices input').forEach(box => { box.checked = false; });
  }

  return { names, followed, load, initSettings, saveSettings, resetSettings };
})();
