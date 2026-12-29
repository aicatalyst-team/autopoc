<script setup>
import {useIsSlideActive} from '@slidev/client'
import TopoLoop from '../vendor/topoloop/src/TopoLoop.vue'
import {redhatTheme} from './redhat-theme'
import views from './views.json'
const props=defineProps({scene:String})
const active=useIsSlideActive()
const view=views[props.scene]
const theme={...redhatTheme,neutral:'#0066a0',bg:['#f6f7f7','#f6f7f7','#eceff1'],node:{pod:'#88b9c5',store:'#e9b378',external:'#bdcdd3',control:'#e68380'}}
</script>
<template>
<div class="setup" :data-view="scene">
<div class="topo"><TopoLoop v-if="active" :spec="view.spec" :theme="theme" :seed="7" :rate="0.85"/></div>
<header><p>OpenShell deployment on OpenShift</p><h1>{{view.heading}}</h1></header>
<aside><section v-for="fact in view.facts" :key="fact[0]"><h2>{{fact[0]}}</h2><p>{{fact[1]}}</p></section></aside>
<footer><span>Architecture diagram · December 9 deployment</span><img src="/brand/logos/redhat-logo-standard.svg" alt="Red Hat"></footer>
</div>
</template>
<style>
@font-face{font-family:RHD;src:url('/brand/fonts/RedHatDisplay-Medium.woff2')}@font-face{font-family:RHT;src:url('/brand/fonts/RedHatText-Regular.woff2')}
.setup{position:absolute;inset:0;overflow:hidden;background:white;color:#151515;font:24px/1.32 RHT,sans-serif}
.setup .topo{position:absolute;inset:113px 16px 65px 18px}
.setup .tl-hud-top,.setup .tl-acts{display:none}.setup .tl-node-t{font:500 20px/1.1 RHD,sans-serif;text-shadow:0 0 5px white,0 0 7px white;color:#20272b}.setup .tl-node.on,.setup .tl-node.off{opacity:1}.setup .tl-node-t{background:rgba(250,251,251,.87);border-radius:4px;padding:1px 5px}
.setup header{position:absolute;top:26px;left:44px}.setup header p{color:#a30000;font:500 21px/1.2 RHD;margin:0 0 7px}.setup header h1{font:500 49px/1.12 RHD;margin:0;letter-spacing:-.032em}
.setup aside{position:absolute;right:40px;top:159px;width:400px;background:#fff;padding:0 26px;border-left:3px solid #e00}.setup aside section{padding:14px 0 19px}.setup aside h2{font:500 28px/1.2 RHD;margin:0 0 5px;color:#151515}.setup aside p{font:400 22px/1.35 RHT;margin:0;color:#444}.setup footer{position:absolute;bottom:13px;left:46px;right:44px;display:flex;align-items:center;justify-content:space-between;font:18px RHT;color:#555}.setup footer img{width:132px;height:37px}
</style>
