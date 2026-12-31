// Optional enrichment. The Papers feed never depends on a successful heat fetch.
const Heat = (() => {
  const trending = new URLSearchParams(location.search).get('view') === 'trending';
  const toolbar = document.getElementById('heatToolbar');
  const picker = document.getElementById('topicFilter');
  const intro = document.getElementById('trendingHeader');
  const index = new Map();
  let snapshot;
  let ready = false;
  let mode = trending ? 'heat' : 'default';

  function get(paper) {
    return index.get(paper.id);
  }

  function followed(paper) {
    return get(paper)?.topics.some(id => Topics.followed.includes(id));
  }

  function renderIntro(visible) {
    const { total, window_days, updated_at, daily, tracked } = snapshot;
    const topic = picker.value;
    const filtered = topic === 'following' || currentCategory !== 'all';
    const label = topic === 'following' ? 'Following' : Topics.names.get(topic) || 'All topics';
    const counts = Object.entries(daily).map(([day, row]) => [
      day, filtered ? visible.filter(p => p.date === day).length : Number(row[topic]) || 0
    ]);
    const high = Math.max(...counts.map(([, count]) => count), 1);
    const date = new Date(updated_at).toLocaleString('en-GB', {
      day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', timeZone: 'UTC'
    });
    const bars = counts.map(([day, count]) => `
      <div class="volume-bar" title="${escapeHtml(day)} · ${count} papers">
        <b>${count}</b><i style="height:${Math.round(34 * count / high)}px"></i>
        <span>${escapeHtml(day.slice(5))}</span>
      </div>`).join('');
    intro.innerHTML = `
      <div>
        <div class="trend-kicker">${Number(window_days)} DAYS &nbsp; / &nbsp; ${escapeHtml(date)} UTC</div>
        <h1>Trending</h1>
        <p>${Number(tracked).toLocaleString()} of ${Number(total).toLocaleString()} papers with public signals or project links.</p>
      </div>
      <div class="volume">
        <div class="volume-title">${escapeHtml(label)} · ${filtered ? 'filtered' : 'indexed'} papers by date</div>
        <div class="volume-chart">${bars}</div>
      </div>`;
  }

  function showTrending() {
    const data = {};
    for (const { id, paper, date, topics, links, heat, history } of snapshot.papers) {
      index.set(id, { topics, links, heat, history });
      const parsed = parseJsonlData(JSON.stringify(paper), date);
      for (const [category, rows] of Object.entries(parsed)) {
        (data[category] ??= []).push(...rows);
      }
    }
    paperData = data;
    renderCategoryFilter(getAllCategories(data));
    renderPapers();
  }

  async function init() {
    if (trending) {
      document.title = 'Trending - Daily arXiv AI Enhanced';
      document.querySelector('.date-selector').hidden = true;
      const active = document.querySelector('.site-nav-link.active');
      active.classList.remove('active');
      active.removeAttribute('aria-current');
      const tab = document.querySelector('.site-nav-link[href*="view=trending"]');
      tab.classList.add('active');
      tab.setAttribute('aria-current', 'page');
      intro.hidden = false;
      intro.textContent = 'Loading trending papers…';
    }

    try {
      const name = trending ? 'trending' : 'latest';
      const [response] = await Promise.all([
        fetch(DATA_CONFIG.getDataUrl(`heat/${name}.json`), { signal: AbortSignal.timeout(15000) }),
        Topics.load().catch(() => {})
      ]);
      if (!response.ok) throw new Error(`Heat index: HTTP ${response.status}`);
      snapshot = await response.json();
      if (!snapshot.papers || !snapshot.daily || !Array.isArray(snapshot.dates)
          || Array.isArray(snapshot.papers) !== trending) throw new Error('Invalid heat index');
      for (const info of Object.values(snapshot.papers)) {
        if (!Array.isArray(info?.topics) || (trending && !info.paper)) throw new Error('Invalid heat record');
      }
      toolbar.addEventListener('click', event => {
        const button = event.target.closest('[data-sort]');
        if (!button) return;
        mode = button.dataset.sort;
        renderPapers();
      });
      picker.addEventListener('change', renderPapers);
      ready = true;
      if (trending) {
        toolbar.querySelector('[data-sort="default"]').remove();
        showTrending();
      } else {
        for (const [id, info] of Object.entries(snapshot.papers)) index.set(id, info);
        if (document.querySelector('#paperContainer .paper-card')) renderPapers();
      }
    } catch (error) {
      ready = false;
      index.clear();
      toolbar.hidden = true;
      if (!trending) return;
      document.querySelector('.category-nav').hidden = true;
      intro.textContent = 'Trending';
      document.getElementById('paperContainer').innerHTML =
        '<div class="loading-container"><p>Heat data is unavailable. Try again later or <a href="index.html">browse Papers</a>.</p></div>';
    }
  }

  function rank(papers) {
    const covered = papers.some(p => index.has(p.id));
    toolbar.hidden = !covered && !trending;
    if (toolbar.hidden) return papers;
    const selected = picker.value || 'all';
    const counts = new Map();
    for (const paper of papers) {
      for (const id of get(paper)?.topics || []) counts.set(id, (counts.get(id) || 0) + 1);
    }
    picker.replaceChildren(new Option('All topics', 'all'));
    if (Topics.followed.length) picker.add(new Option('Following', 'following'));
    for (const [id, name] of Topics.names) {
      if (counts.has(id)) picker.add(new Option(`${name} · ${counts.get(id)}`, id));
    }
    picker.value = [...picker.options].some(o => o.value === selected) ? selected : 'all';
    if (picker.value === 'following') papers = papers.filter(followed);
    else if (picker.value !== 'all') papers = papers.filter(p => get(p)?.topics.includes(picker.value));
    if (trending) renderIntro(papers);

    for (const button of toolbar.querySelectorAll('[data-sort]')) {
      button.setAttribute('aria-pressed', String(mode === button.dataset.sort));
    }
    const rising = mode === 'rising';
    const count = document.getElementById('heatCount');
    count.textContent = `${papers.length} papers`;
    if (rising && papers.some(p => get(p)?.heat?.estimated)) count.textContent += ' · ≈ estimated';
    if (mode === 'default') return papers;

    const searching = Boolean(textSearchQuery.trim());
    if (mode === 'smart' && !searching) {
      for (const paper of papers) {
        if (followed(paper)) {
          paper.isMatched = true;
          (paper.matchReason ??= []).push('Followed topic');
        }
      }
    }
    return papers.sort((a, b) => {
      if ((searching || mode === 'smart') && a.isMatched !== b.isMatched) return a.isMatched ? -1 : 1;
      const x = get(a)?.heat;
      const y = get(b)?.heat;
      if (rising) {
        const diff = (y?.velocity || 0) - (x?.velocity || 0);
        if (diff) return diff;
      }
      return (y?.score || 0) - (x?.score || 0) || (y?.stars || 0) - (x?.stars || 0);
    });
  }

  function safeLink(url) {
    return typeof url === 'string' && /^https?:\/\//i.test(url) ? url : '';
  }

  function codeUrl(paper) {
    return safeLink(get(paper)?.links?.code_repos?.[0]) || safeLink(paper.code_url);
  }

  function link(url, label) {
    return safeLink(url)
      ? `<a href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(label)}</a>`
      : '';
  }

  function badge(paper) {
    const h = get(paper)?.heat;
    if (!h) return '';
    const rising = mode === 'rising';
    const value = rising ? h.velocity : h.score;
    const label = rising ? 'Growth' : 'Heat';
    const mark = rising && h.estimated && value ? '≈' : '';
    return `<span class="heat-badge ${value ? 'positive' : ''}" title="${label} / ${rising ? 25 : 100}">${label} ${mark}${Number(value).toFixed(1)}</span>`;
  }

  function links(paper, expanded = false) {
    const { links = {}, heat } = get(paper) || {};
    const stars = heat?.stars || paper.code_stars || 0;
    const code = codeUrl(paper);
    const assets = links.hf_assets || [];
    const chips = [link(code, stars ? `Code ★ ${stars}` : 'Code')];
    const hf = links.hf_paper;
    if (hf) chips.push(link(hf, heat?.hf_upvotes ? `HF ↑ ${heat.hf_upvotes}` : 'HF Paper'));
    if (expanded) {
      for (const repo of (links.code_repos || []).slice(1)) chips.push(link(repo, 'Code'));
      for (const asset of assets) chips.push(link(asset.url, `HF ${asset.type} · ${asset.id}`));
      for (const url of links.project_pages || []) chips.push(link(url, 'Project'));
      for (const url of links.page_repos || []) chips.push(link(url, 'Site source'));
    } else {
      if (!hf && assets.length) chips.push(link(assets[0].url, `HF ${assets[0].type}`));
      if (links.project_pages?.length && links.project_pages[0] !== code) chips.push(link(links.project_pages[0], 'Project'));
    }
    return `<div class="resource-links">${chips.join('')}</div>`;
  }

  function topics(paper) {
    const labels = (get(paper)?.topics || []).filter(id => Topics.names.has(id)).map(id => {
      const match = Topics.followed.includes(id);
      return `<span class="topic-chip${match ? ' followed' : ''}">${match ? '★ ' : ''}${escapeHtml(Topics.names.get(id))}</span>`;
    });
    return labels.length ? `<div class="paper-topics">${labels.join('')}</div>` : '';
  }

  function details(paper) {
    const info = get(paper);
    if (!info) return '';
    const h = info.heat;
    if (!h) return topics(paper);
    const note = !info.history?.length ? 'No growth measurements yet' : h.estimated ? 'First observation · estimated growth'
      : `Since ${escapeHtml(info.history?.at(-2)?.d || 'the previous snapshot')} · +${Number(h.delta_stars)} stars · +${Number(h.delta_hf)} HF votes & likes`;
    return `<section class="heat-details">
      <div class="score-row"><strong>Heat ${Number(h.score)} / 100</strong>
        <span>Community ${Number(h.community)} / 65</span><span>Growth ${Number(h.velocity)} / 25</span>
        <span>Openness ${Number(h.promo)} / 10</span></div>
      <small>${note}</small>
      ${topics(paper)}${links(paper, true)}
    </section>`;
  }

  return { trending, get ready() { return ready; }, init, rank, badge, topics, links, codeUrl, details };
})();
