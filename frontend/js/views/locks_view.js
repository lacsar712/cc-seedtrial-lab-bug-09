export const locksView = `
<section class="view" v-if="tab===6">
  <header class="view-head">
    <h2>争用锁</h2>
    <p class="muted">发证互斥占位「证锁互斥」：同键双人抢锁，败方只留争用痕、禁写正式证</p>
  </header>
  <div class="toolbar" v-if="canDispatch">
    <input v-model="lockKey" placeholder="锁键 cert:season:variety:证锁互斥" />
    <button class="btn accent" @click="acquireLock">抢锁</button>
    <button class="btn" @click="releaseLock">释放</button>
  </div>
  <div class="callout bad" v-if="lockContention">
    争用落败：锁仍由 <b>{{ lockContention.holder }}</b> 持有，本会话仅留争用痕，未夺锁、不可写正式证。
  </div>
  <div class="callout warn" v-if="lockAcquired">
    已持锁：<b>{{ lockAcquired.holder }}</b>，可在证书页走同事务正式发证。
  </div>
  <table class="data-table">
    <thead><tr><th>键</th><th>持有人</th><th>获取时刻</th><th>TTL</th><th>状态</th><th>争用落败留痕</th></tr></thead>
    <tbody>
      <tr v-for="l in locks" :key="l.lock_key">
        <td>{{ l.lock_key }}</td>
        <td>{{ l.holder }}</td>
        <td>{{ l.acquired_at }}</td>
        <td class="num">{{ l.ttl_seconds }}</td>
        <td>
          <span class="pill" :class="l.grant_audited ? 'locked' : 'warn'">
            {{ l.grant_audited ? '持锁中·痕齐' : '持锁中·缺获取痕' }}
          </span>
        </td>
        <td>
          <span v-if="(l.contention_actors || []).length" class="pill bad">{{ l.contention_actors.join('、') }}</span>
          <span v-else class="muted">无</span>
        </td>
      </tr>
      <tr v-if="!locks.length"><td colspan="6" class="muted">暂无持锁行</td></tr>
    </tbody>
  </table>
  <p class="hint">落败会话不会改写持锁人，也不会返回夺锁成功；正式发证在服务端同事务核对锁痕，败方写入即回滚。</p>
</section>`;
