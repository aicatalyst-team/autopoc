<script setup>
import { computed, onMounted, shallowRef } from 'vue'
import { useIsSlideActive } from '@slidev/client'
import TopoLoop from '../vendor/topoloop/src/TopoLoop.vue'
import { redhatTheme } from './redhat-theme'

const active = useIsSlideActive()
const slide = shallowRef(null)
onMounted(() => {
  if (active.value) window.showOpening = data => { slide.value = data }
})
const theme = { ...redhatTheme, neutral: '#0066a0', bg: ['#f6f7f7','#f6f7f7','#eceff1'],
  node: { pod:'#88b9c5', store:'#e9b378', external:'#bdcdd3', control:'#e68380' } }
const spec = computed(() => {
  const { nodes, heading } = slide.value
  if (!nodes) return null
  const path = nodes.map((_, i) => String(i))
  return {
    title: heading, loop: 8,
    nodes: nodes.map(([label, kind], i) => ({
      id: path[i], label, kind, pos: [8 * i / (nodes.length - 1) - 4, i % 2 ? 1.45 : 0, i % 2 ? -1.5 : 0],
      anchor: i % 2 ? 'up' : 'down'
    })),
    edges: path.slice(1).map((id, i) => [path[i], id]),
    paths: { route: { via: path } },
    acts: [{ id:1, t0:0, t1:8, title:heading, path:'route', tone:'neutral' }]
  }
})
</script>

<template>
  <div v-if="active && slide" class="opening" :data-step="slide.index" :class="{ diagram: spec }">
    <header><strong>{{ slide.section }}</strong><h1>{{ slide.heading }}</h1></header>
    <div v-if="spec" class="topo">
      <TopoLoop :key="slide.index" :spec="spec" :theme="theme" :seed="7" />
    </div>
    <div class="facts">
      <section v-for="([name, detail], i) in slide.facts" :key="i">
        <span v-if="!spec">0{{ i + 1 }}</span>
        <h2>{{ name }}</h2><p>{{ detail }}</p>
      </section>
    </div>
    <footer><span>{{ slide.footer }}</span><img src="/brand/logos/redhat-logo-standard.svg" alt="Red Hat"></footer>
  </div>
</template>
<style>
@font-face{font-family:RHD;src:url('/brand/fonts/RedHatDisplay-Medium.woff2')}
@font-face{font-family:RHT;src:url('/brand/fonts/RedHatText-Regular.woff2')}
.opening{position:absolute;inset:0;background:white;color:#151515;font:24px/1.32 RHT,sans-serif}
.opening header{position:absolute;top:34px;left:54px}
.opening strong{color:#a30000;font:500 22px RHD}
.opening h1{font:500 48px/1.1 RHD;margin:9px 0;letter-spacing:-.03em}
.opening .facts{position:absolute;inset:183px 54px 116px;display:flex;gap:26px}
.opening section{flex:1;background:#f4f5f6;padding:30px 24px;border-top:4px solid #e00;overflow-wrap:anywhere}
.opening section span{font:500 44px RHD;color:#a30000}
.opening h2{font:500 30px/1.18 RHD;margin:33px 0 16px}
.opening p{font:400 25px/1.35 RHT;margin:0;color:#383838}
.opening footer{position:absolute;bottom:21px;left:54px;right:44px;display:flex;align-items:center;justify-content:space-between;font:20px RHT;color:#555}
.opening footer img{width:132px;height:37px}
.opening .topo{position:absolute;inset:137px 24px 80px;overflow:hidden}
.opening .tl-wrap{transform-origin:32% 50%;transform:scale(1.62)}
.opening .tl-hud-top,.opening .tl-acts{display:none}
.opening .tl-node-t{font:500 14px/1.1 RHD;color:#20272b;background:#fafbfbef;border-radius:4px;padding:2px 5px}
.opening .tl-node.on,.opening .tl-node.off{opacity:1}
.opening.diagram .facts{inset:150px 40px 94px auto;width:393px;background:white;flex-direction:column;justify-content:center;gap:16px;padding:0 21px;border-left:3px solid #e00}
.opening.diagram section{border:0;padding:0;background:white;flex:none}
.opening.diagram h2{font-size:26px;margin:0 0 4px}
.opening.diagram p{font-size:22px}
</style>
