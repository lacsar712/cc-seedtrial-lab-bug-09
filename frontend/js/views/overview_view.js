export const overviewView = `
<section class="view" v-if="tab===0">
  <header class="view-head"><h2>审定总览</h2><p class="muted">试验季 · 小区 · DUS · 证书同源计数</p></header>
  <div class="cards">
    <div class="card"><div class="k">试验季</div><div class="v">{{ overview.seasons }}</div></div>
    <div class="card"><div class="k">小区</div><div class="v">{{ overview.plots }}</div></div>
    <div class="card"><div class="k">性状行</div><div class="v">{{ overview.phenotype_rows }}</div></div>
    <div class="card"><div class="k">DUS已封</div><div class="v">{{ overview.dus_sealed }}</div></div>
    <div class="card"><div class="k">正式证</div><div class="v">{{ overview.certs_formal }}</div></div>
    <div class="card"><div class="k">草案证</div><div class="v">{{ overview.certs_draft }}</div></div>
    <div class="card" :class="{ 'card-red': overview.paint_chip && !overview.paint_chip.aligned }">
      <div class="k">{{ (overview.paint_chip && overview.paint_chip.title) || overview.paint_title || "证锁互斥" }}</div>
      <div class="v" :class="overview.paint_chip && overview.paint_chip.aligned ? 'ok-text' : 'bad-text'">
        {{ (overview.paint_chip && overview.paint_chip.chip) || "—" }}
      </div>
    </div>
  </div>
  <div class="callout bad" v-if="overview.paint_chip && !overview.paint_chip.aligned">
    <h3>证锁互斥告警：败方无锁仍写正式证</h3>
    <p>检测到 <b>{{ overview.paint_chip.unbacked_formal }}</b> 张正式证无同键持锁痕背书，不得计为有效正式（假绿已转红）。</p>
    <ul class="plain-list">
      <li v-for="u in (overview.paint_chip.unbacked_items || [])" :key="u.cert_id">
        证号 {{ u.cert_no || u.cert_id }} · 开立人 {{ u.created_by }} · 当前持锁人 {{ u.holder || '无锁痕' }}
      </li>
    </ul>
  </div>
  <div class="callout ok" v-else-if="overview.paint_chip && overview.paint_chip.aligned">
    证锁互斥口径已齐：正式证均由同键持锁人在同事务写入，无败方脏写。
  </div>
  <div class="panel">
    <h3>当前试验季看板</h3>
    <div class="toolbar">
      <select v-model.number="selectedSeason"><option v-for="s in seasons" :key="s.id" :value="s.id">{{ s.code }} · {{ s.crop }}</option></select>
      <button class="btn" @click="loadSeasonBoard">刷新</button>
    </div>
    <p class="muted" v-if="seasonBoard">入试 {{ seasonBoard.entries }} · 小区 {{ seasonBoard.plots }} · DUS {{ formatMap(seasonBoard.dus_by_status) }} · 证书 {{ formatMap(seasonBoard.certs_by_kind) }}</p>
  </div>
</section>`;
