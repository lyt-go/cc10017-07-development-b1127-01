<template>
  <section class="page">
    <header class="page-head">
      <div>
        <h2>跨模块数据流</h2>
        <p class="page-desc">展示完整的勘察业务数据链路：项目登记→钻孔记录→地层划分→土样采集→室内试验→承载力分析→勘察报告</p>
      </div>
    </header>

    <div v-if="loading" class="empty-state">加载中...</div>
    <div v-else-if="errorMsg" class="error-text">{{ errorMsg }}</div>

    <div v-for="(chain, idx) in chains" :key="idx" class="chain-block">
      <h3 class="chain-title">项目：{{ chain.project['项目名称'] }}（{{ chain.project['项目编号'] }}）</h3>
      <p class="chain-desc">状态：{{ chain.project['status'] }} | 工程地点：{{ chain.project['工程地点'] }}</p>

      <!-- Boreholes -->
      <div v-for="bh in chain.boreholes" :key="bh.borehole['钻孔编号']" class="bh-block">
        <h4>钻孔：{{ bh.borehole['钻孔编号'] }}（{{ bh.borehole['status'] }}）深度 {{ bh.borehole['钻孔深度(m)'] }}m</h4>

        <details class="detail-section">
          <summary>地层划分（{{ bh.strata.length }}层）</summary>
          <table class="mini-table" v-if="bh.strata.length">
            <thead><tr><th>层序</th><th>岩土名称</th><th>层底深度(m)</th><th>颜色</th><th>状态</th></tr></thead>
            <tbody>
              <tr v-for="s in bh.strata" :key="s.id">
                <td>{{ s['层序编号'] }}</td>
                <td>{{ s['岩土名称'] }}</td>
                <td>{{ s['层底深度(m)'] }}</td>
                <td>{{ s['颜色描述'] }}</td>
                <td>{{ s.status }}</td>
              </tr>
            </tbody>
          </table>
          <p v-else class="empty-state">暂无地层划分数据</p>
        </details>

        <details class="detail-section">
          <summary>土样采集（{{ bh.soil_samples.length }}件）</summary>
          <table class="mini-table" v-if="bh.soil_samples.length">
            <thead><tr><th>样品编号</th><th>取样深度(m)</th><th>类型</th><th>方法</th><th>状态</th></tr></thead>
            <tbody>
              <tr v-for="s in bh.soil_samples" :key="s.id">
                <td>{{ s['样品编号'] }}</td>
                <td>{{ s['取样深度(m)'] }}</td>
                <td>{{ s['样品类型'] }}</td>
                <td>{{ s['取样方法'] }}</td>
                <td>{{ s.status }}</td>
              </tr>
            </tbody>
          </table>
          <p v-else class="empty-state">暂无土样数据</p>
        </details>

        <details class="detail-section">
          <summary>原位测试（{{ bh.in_situ_tests.length }}次）</summary>
          <table class="mini-table" v-if="bh.in_situ_tests.length">
            <thead><tr><th>测试编号</th><th>类型</th><th>深度(m)</th><th>结果</th><th>状态</th></tr></thead>
            <tbody>
              <tr v-for="t in bh.in_situ_tests" :key="t.id">
                <td>{{ t['测试编号'] }}</td>
                <td>{{ t['测试类型'] }}</td>
                <td>{{ t['测试深度(m)'] }}</td>
                <td>{{ t['测试结果'] }}</td>
                <td>{{ t.status }}</td>
              </tr>
            </tbody>
          </table>
          <p v-else class="empty-state">暂无原位测试数据</p>
        </details>

        <details class="detail-section">
          <summary>岩样鉴定（{{ bh.rock_samples.length }}件）</summary>
          <table class="mini-table" v-if="bh.rock_samples.length">
            <thead><tr><th>岩样编号</th><th>岩石名称</th><th>风化程度</th><th>RQD</th><th>状态</th></tr></thead>
            <tbody>
              <tr v-for="r in bh.rock_samples" :key="r.id">
                <td>{{ r['岩样编号'] }}</td>
                <td>{{ r['岩石名称'] }}</td>
                <td>{{ r['风化程度'] }}</td>
                <td>{{ r['RQD指标'] }}</td>
                <td>{{ r.status }}</td>
              </tr>
            </tbody>
          </table>
          <p v-else class="empty-state">暂无岩样数据</p>
        </details>

        <details class="detail-section">
          <summary>水文观测（{{ bh.groundwater_obs.length }}次）</summary>
          <table class="mini-table" v-if="bh.groundwater_obs.length">
            <thead><tr><th>钻孔编号</th><th>初见水位(m)</th><th>稳定水位(m)</th><th>水温(℃)</th><th>状态</th></tr></thead>
            <tbody>
              <tr v-for="g in bh.groundwater_obs" :key="g.id">
                <td>{{ g['钻孔编号'] }}</td>
                <td>{{ g['初见水位(m)'] }}</td>
                <td>{{ g['稳定水位(m)'] }}</td>
                <td>{{ g['水温(℃)'] }}</td>
                <td>{{ g.status }}</td>
              </tr>
            </tbody>
          </table>
          <p v-else class="empty-state">暂无水文观测数据</p>
        </details>

        <details class="detail-section">
          <summary>钻探日志（{{ bh.drilling_logs.length }}条）</summary>
          <table class="mini-table" v-if="bh.drilling_logs.length">
            <thead><tr><th>回次</th><th>进尺(m)</th><th>采取率(%)</th><th>异常</th><th>状态</th></tr></thead>
            <tbody>
              <tr v-for="d in bh.drilling_logs" :key="d.id">
                <td>{{ d['钻进回次'] }}</td>
                <td>{{ d['进尺深度(m)'] }}</td>
                <td>{{ d['岩芯采取率(%)'] }}</td>
                <td>{{ d['钻进异常'] }}</td>
                <td>{{ d.status }}</td>
              </tr>
            </tbody>
          </table>
          <p v-else class="empty-state">暂无钻探日志数据</p>
        </details>
      </div>

      <!-- Lab tests -->
      <details class="detail-section" v-if="chain.lab_tests.length">
        <summary>室内试验（{{ chain.lab_tests.length }}项）</summary>
        <table class="mini-table">
          <thead><tr><th>试验编号</th><th>样品</th><th>项目</th><th>方法</th><th>试验人</th><th>状态</th></tr></thead>
          <tbody>
            <tr v-for="t in chain.lab_tests" :key="t.id">
              <td>{{ t['试验编号'] }}</td>
              <td>{{ t['样品编号'] }}</td>
              <td>{{ t['试验项目'] }}</td>
              <td>{{ t['试验方法'] }}</td>
              <td>{{ t['试验人'] }}</td>
              <td>{{ t.status }}</td>
            </tr>
          </tbody>
        </table>
      </details>

      <details class="detail-section" v-if="chain.split_handovers && chain.split_handovers.length">
        <summary>分样交接单（{{ chain.split_handovers.length }}张）</summary>
        <table class="mini-table">
          <thead><tr><th>交接单编号</th><th>样品</th><th>本轮可开做</th><th>待补样</th><th>可用量</th><th>可用余额</th><th>状态</th></tr></thead>
          <tbody>
            <tr v-for="h in chain.split_handovers" :key="h.id">
              <td>{{ h['交接单编号'] }}</td>
              <td>{{ h['样品编号'] }}</td>
              <td>{{ (h['本轮可开做项目'] || []).join('、') || '无' }}</td>
              <td>{{ (h['待补样项目'] || []).join('、') || '无' }}</td>
              <td>{{ grams(h['可用量']) }}</td>
              <td>{{ grams(h['可用余额']) }}</td>
              <td>{{ h.status }}</td>
            </tr>
          </tbody>
        </table>
      </details>

      <!-- Bearing capacity -->
      <details class="detail-section" v-if="chain.bearing_analyses.length">
        <summary>承载力分析（{{ chain.bearing_analyses.length }}项）</summary>
        <table class="mini-table">
          <thead><tr><th>分析对象</th><th>持力层深度(m)</th><th>特征值(kPa)</th><th>变形模量(MPa)</th><th>状态</th></tr></thead>
          <tbody>
            <tr v-for="ba in chain.bearing_analyses" :key="ba.id">
              <td>{{ ba['分析对象'] }}</td>
              <td>{{ ba['持力层深度(m)'] }}</td>
              <td>{{ ba['承载力特征值(kPa)'] }}</td>
              <td>{{ ba['变形模量(MPa)'] }}</td>
              <td>{{ ba.status }}</td>
            </tr>
          </tbody>
        </table>
      </details>

      <!-- Reports -->
      <details class="detail-section" v-if="chain.reports.length">
        <summary>勘察报告（{{ chain.reports.length }}份）</summary>
        <table class="mini-table">
          <thead><tr><th>报告编号</th><th>章节</th><th>编写人</th><th>校核人</th><th>状态</th></tr></thead>
          <tbody>
            <tr v-for="r in chain.reports" :key="r.id">
              <td>{{ r['报告编号'] }}</td>
              <td>{{ r['报告章节'] }}</td>
              <td>{{ r['编写人'] }}</td>
              <td>{{ r['校核人'] }}</td>
              <td>{{ r.status }}</td>
            </tr>
          </tbody>
        </table>
      </details>

      <!-- Quality checks -->
      <details class="detail-section" v-if="chain.quality_checks.length">
        <summary>质量审查（{{ chain.quality_checks.length }}项）</summary>
        <table class="mini-table">
          <thead><tr><th>审查对象</th><th>类型</th><th>结论</th><th>不符合项</th><th>状态</th></tr></thead>
          <tbody>
            <tr v-for="qc in chain.quality_checks" :key="qc.id">
              <td>{{ qc['审查对象'] }}</td>
              <td>{{ qc['审查类型'] }}</td>
              <td>{{ qc['审查结论'] }}</td>
              <td>{{ qc['不符合项'] }}</td>
              <td>{{ qc.status }}</td>
            </tr>
          </tbody>
        </table>
      </details>

      <!-- Survey points -->
      <details class="detail-section" v-if="chain.survey_points.length">
        <summary>测绘布点（{{ chain.survey_points.length }}个）</summary>
        <table class="mini-table">
          <thead><tr><th>测点编号</th><th>坐标X(m)</th><th>坐标Y(m)</th><th>高程(m)</th><th>状态</th></tr></thead>
          <tbody>
            <tr v-for="sp in chain.survey_points" :key="sp.id">
              <td>{{ sp['测点编号'] }}</td>
              <td>{{ sp['坐标X(m)'] }}</td>
              <td>{{ sp['坐标Y(m)'] }}</td>
              <td>{{ sp['高程(m)'] }}</td>
              <td>{{ sp.status }}</td>
            </tr>
          </tbody>
        </table>
      </details>

      <!-- Profiles -->
      <details class="detail-section" v-if="chain.profiles.length">
        <summary>剖面图（{{ chain.profiles.length }}份）</summary>
        <table class="mini-table">
          <thead><tr><th>剖面编号</th><th>起点</th><th>终点</th><th>水平/垂直比例尺</th><th>状态</th></tr></thead>
          <tbody>
            <tr v-for="pf in chain.profiles" :key="pf.id">
              <td>{{ pf['剖面编号'] }}</td>
              <td>{{ pf['剖面起点'] }}</td>
              <td>{{ pf['剖面终点'] }}</td>
              <td>{{ pf['水平比例尺'] }} / {{ pf['垂直比例尺'] }}</td>
              <td>{{ pf.status }}</td>
            </tr>
          </tbody>
        </table>
      </details>

      <!-- Archives -->
      <details class="detail-section" v-if="chain.archives.length">
        <summary>数据归档（{{ chain.archives.length }}项）</summary>
        <table class="mini-table">
          <thead><tr><th>归档对象</th><th>类型</th><th>数据量(MB)</th><th>保管期限(年)</th><th>状态</th></tr></thead>
          <tbody>
            <tr v-for="da in chain.archives" :key="da.id">
              <td>{{ da['归档对象'] }}</td>
              <td>{{ da['归档类型'] }}</td>
              <td>{{ da['数据量(MB)'] }}</td>
              <td>{{ da['保管期限(年)'] }}</td>
              <td>{{ da.status }}</td>
            </tr>
          </tbody>
        </table>
      </details>
    </div>

    <div v-if="chains.length === 0 && !loading && !errorMsg" class="empty-state">
      暂无跨模块数据流数据
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { fetchJson } from '@/api/client'

function grams(value: unknown) {
  return value === null || value === undefined ? '未知' : String(value)
}

type ChainData = {
  chains: any[]
  total_projects: number
  modules_linked: number
  dataflow_description: string
}

const chains = ref<any[]>([])
const loading = ref(true)
const errorMsg = ref('')

onMounted(async () => {
  try {
    const result = await fetchJson<ChainData>('/api/cross-module/chain')
    chains.value = result.chains
  } catch (err: any) {
    errorMsg.value = err.message || '跨模块数据加载失败'
  } finally {
    loading.value = false
  }
})
</script>

<style scoped>
.chain-block {
  border: 1px solid var(--color-border);
  border-radius: 8px;
  padding: 16px;
  margin-bottom: 20px;
  background: var(--color-surface);
}
.chain-title { margin: 0 0 4px; font-size: 1.1rem; }
.chain-desc { color: var(--color-muted); font-size: 0.85rem; }
.bh-block {
  margin: 12px 0;
  padding: 12px;
  border-left: 3px solid var(--color-primary);
  background: var(--color-surface-alt);
  border-radius: 4px;
}
.bh-block h4 { margin: 0 0 8px; }
.detail-section { margin: 8px 0; }
.detail-section summary {
  cursor: pointer;
  font-weight: 500;
  padding: 4px 0;
  color: var(--color-primary);
}
.detail-section summary:hover { text-decoration: underline; }
.mini-table {
  width: 100%;
  border-collapse: collapse;
  margin: 8px 0;
  font-size: 0.85rem;
}
.mini-table th, .mini-table td {
  border: 1px solid var(--color-border);
  padding: 4px 8px;
  text-align: left;
}
.mini-table th { background: var(--color-surface-alt); font-weight: 600; }
.empty-state { color: var(--color-muted); text-align: center; padding: 20px 0; }
.error-text { color: var(--color-danger); padding: 16px; }
</style>