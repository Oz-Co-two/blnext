// 似ている人の画面: 上位の人（類似度・共通曲数・国内順位・acc/pass/tech の比率）と、選んだ人との共通曲での精度の比較
import { api } from '../api.js';
import { t, tf } from '../i18n.js';
import { h, fmt, songCover } from '../util.js';
import * as refresh from '../refresh.js';
import { P, load as loadPresets, open as openPreset, srcMark } from '../presets.js';
import { foldable } from '../replays.js';

let sel = null;

/** 上のタブ。似ている人の表がセットで変わるのは、似ている人の計算に効く設定が違う時だけなので、その値が同じセットを1つのタブに
 *  まとめる（まとめ方はサーバー＝serve.py の _similar_groups。ここは受け取って出すだけ）。まとまりが1つなら出さない。
 *  押すと、開いているセットがそのまとまりに無ければ先頭のセットを開く（プレイリストの画面などで開くセットも変わる＝セットのタブと同じ）。
 *  並べ替え・セットを足す・アーカイブはプレイリストの画面のタブで行う。
 *  データの取り先（BeatLeader / ScoreSaber）が違うセットは別のまとまり（source は計算の設定）。marks（ScoreSaber を使う時だけ。プレイリストの画面の
 *  タブと同じ条件）なら、まとまりの名前の前に「BL」「SS」の印を出す（ScoreSaber 対応の段階 3） */
function groupTabs(groups, redraw, marks){
  if(!groups || groups.length < 2) return null;
  const tab = g => {
    const name = g.names.join(t('ui.sep', '・'));
    return h('button', {class: 'presetTab' + (g.on ? ' on' : ''), role: 'tab', 'aria-selected': g.on ? 'true' : 'false',
      dataset: {presets: g.ids.join(' ')}, title: name,
      onclick: async () => { if(g.on) return; if(await openPreset(g.ids[0])) redraw(); }}, marks ? srcMark(g.source) : null, name);
  };
  return h('div', {class: 'presetTabs simGroups', role: 'tablist'},
    h('span', {class: 'presetLbl mute small', title: t('sim.groupTip', '似ている人の数え方に効く設定（設定の「計算」の「共通曲の最低数」「似ている人の人数」など）が同じセットは、同じ表になるので1つにまとめています')},
      t('ps.label', 'セット')),
    groups.map(tab));
}

export async function render(main){
  await loadPresets();
  const r = await api('similar', {preset: P.active});   // 似ている人の数え方はセットの計算の設定による
  if(!r.ok || !r.hasData){
    main.append(h('section', {class: 'card empty'}, h('h2', {}, t('sim.noData', 'まだ計算できません')),
      h('p', {class: 'mute'}, refresh.running() ? t('rec.loading', 'データを取得しています。終わると自動で表示します。')
        : t('rec.noDataHint', 'プレイヤーを設定し、データを取得してください。'))));
    return;
  }
  const style = st => st && st[0] != null
    ? h('span', {class: 'style', title: 'acc ' + Math.round(100 * st[0]) + '% / pass ' + Math.round(100 * st[1]) + '% / tech ' + Math.round(100 * st[2]) + '%'},
      h('span', {class: 'st acc', style: `width:${100 * st[0]}%`}), h('span', {class: 'st pass', style: `width:${100 * st[1]}%`}),
      h('span', {class: 'st tech', style: `width:${100 * st[2]}%`}))
    : '—';
  const pctS = st => st && st[0] != null ? st.map(x => Math.round(100 * x)).join(' / ') : '';
  // PP の内訳（acc / pass / tech）は BeatLeader にしか無い。ScoreSaber のセットのまとまり（誰にも内訳が無い）では、その列とあなたの行を出さない
  const hasStyle = [r.me, ...r.players].some(p => p.style && p.style[0] != null);
  const detail = h('div', {});
  const rows = r.players.map(p => h('tr', {class: (p.similar ? 'simRow' : 'mute') + (sel === p.id ? ' sel' : ''),
    onclick: e => { document.querySelectorAll('tr.sel').forEach(x => x.classList.remove('sel')); e.currentTarget.classList.add('sel'); pick(p, detail); }},
    h('td', {}, p.similar ? '★' : ''),
    h('td', {class: 'name'}, p.name),
    h('td', {class: 'num'}, '#' + fmt(p.countryRank)),
    h('td', {class: 'num'}, p.sim == null ? '—' : fmt(p.sim, 3)),
    h('td', {class: 'num'}, p.corr == null ? '—' : fmt(p.corr, 3)),
    h('td', {class: 'num'}, fmt(p.overlap)),
    hasStyle ? h('td', {}, style(p.style)) : null));
  main.append(...[
    groupTabs(r.groups, () => { main.replaceChildren(); render(main); }, r.marks),
    h('div', {class: 'pageHead'}, h('h1', {}, t('sim.title', '似ている人')),
      h('span', {class: 'mute'}, tf('sim.sub', '比較対象 {n} 人のうち、共通曲での上振れ・下振れがあなたと似ている順', {n: r.poolSize}))),
    h('div', {class: 'grid2 simGrid'},
      h('section', {class: 'card'},
        hasStyle ? h('div', {class: 'mute small simMe'}, tf('sim.me', 'あなた: acc / pass / tech = {s}', {s: pctS(r.me.style)}), ' ', style(r.me.style),
          h('span', {class: 'legend'}, h('i', {class: 'st acc'}), 'acc', h('i', {class: 'st pass'}), 'pass', h('i', {class: 'st tech'}), 'tech')) : null,
        h('table', {class: 'list'},
          h('thead', {}, h('tr', {}, h('th', {}), h('th', {}, t('sim.th.name', '名前')), h('th', {class: 'num'}, t('sim.th.rank', '国内')),
            h('th', {class: 'num'}, t('sim.th.sim', '類似度')), h('th', {class: 'num'}, t('sim.th.corr', '相関')),
            h('th', {class: 'num'}, t('sim.th.overlap', '共通曲')), hasStyle ? h('th', {}, t('sim.th.style', 'PP の内訳')) : null)),
          h('tbody', {}, rows)),
        h('p', {class: 'mute small'}, hasStyle
          ? t('sim.note', '★ = 未プレイの曲の推定に使う人。類似度 = 共通曲での残差の相関 × 共通曲が少ないほど0へ寄せる係数。PP の内訳の近さは参考（今は順位付けに使っていない）。')
          : t('sim.noteSs', '★ = 未プレイの曲の推定に使う人。類似度 = 共通曲での残差の相関 × 共通曲が少ないほど0へ寄せる係数。ScoreSaber には PP の内訳（acc / pass / tech）がありません。'))),
      detail)].filter(Boolean));
  const chosen = sel && r.players.find(x => x.id === sel);   // 選んでいた人がこの表にいない（別のまとまりに替えた）時は選び直してもらう
  if(chosen) pick(chosen, detail);
  else detail.append(h('section', {class: 'card empty'}, h('p', {class: 'mute'}, t('sim.pick', '左の一覧から人を選ぶと、共通曲での精度を比べます。'))));
}

async function pick(p, detail){
  sel = p.id;
  const r = await api('similar/compare', {id: p.id, preset: P.active});
  if(!r.ok){ detail.replaceChildren(); return; }
  const better = r.maps.filter(m => (m.myRes ?? 0) > (m.theirRes ?? 0)).length;
  detail.replaceChildren(h('section', {class: 'card'},
    h('div', {class: 'cardHead'}, h('h2', {}, tf('sim.cmpTitle', '{name} さんとの共通曲', {name: r.name})),
      h('span', {class: 'mute small'}, tf('sim.cmpN', '{n} 曲（あなたの方が上振れ {b} 曲）', {n: r.maps.length, b: better}))),
    // 精度と上振れは人ごとに1つの欄に2段で出す（7列だと右の欄が箱からはみ出して見えなかった）。画像もこの表だけ小さめ（CSS の .simCmp）。
    // 曲の行を押すと、その下に「自分のリプレイ」の行を開く（replays.js。相手のリプレイは出さない）
    h('div', {class: 'scrollBox'}, h('table', {class: 'list simCmp'},
      h('thead', {}, h('tr', {}, h('th', {class: 'coverCell'}), h('th', {}, t('sim.th.song', '曲・難易度')), h('th', {class: 'num'}, '★'),
        h('th', {class: 'num'}, t('sim.th.mine', 'あなた'), h('div', {class: 'sub'}, t('sim.th.accRes', '精度・上振れ'))),
        h('th', {class: 'num'}, t('sim.th.theirs', 'その人'), h('div', {class: 'sub'}, t('sim.th.accRes', '精度・上振れ'))))),
      h('tbody', {}, r.maps.map(m => foldable(h('tr', {dataset: {id: m.id}},
        h('td', {class: 'coverCell'}, songCover(m.hash)),
        h('td', {class: 'name'}, m.song || m.id, ' ', h('span', {class: 'mute'}, m.difficulty || '')),
        h('td', {class: 'num'}, fmt(m.stars, 2)),
        h('td', {class: 'num'}, m.myAcc == null ? '—' : fmt(100 * m.myAcc, 2) + '%', h('div', {class: 'sub'}, res(m.myRes))),
        h('td', {class: 'num'}, m.theirAcc == null ? '—' : fmt(100 * m.theirAcc, 2) + '%', m.theirMods ? h('span', {class: 'mute'}, ' ' + m.theirMods) : null,
          h('div', {class: 'sub'}, res(m.theirRes)))), {source: r.source, id: m.id, ss: !!P.ss})))))));
}

function res(v){ return v == null ? '—' : (v >= 0 ? '+' : '') + fmt(100 * v, 2) + '%'; }
