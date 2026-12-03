<script setup>
defineProps({
  events: { type: Array, required: true },
})

function formatTime(sec) {
  const m = Math.floor(sec / 60)
  const s = sec % 60
  return `${m}:${s.toString().padStart(2, '0')}`
}

// kill 是旧缓存的类型, 新结果拆成 first_blood / teamfight, 两种都要认
const TYPE_META = {
  first_blood: { icon: '一', label: '一血' },
  kill: { icon: '杀', label: '击杀' },
  teamfight: { icon: '团', label: '团战' },
  end: { icon: '终', label: '终局' },
  tower: { icon: '塔', label: '推塔' },
  roshan: { icon: '肉', label: '肉山' },
  item: { icon: '装', label: '装备' },
  aegis: { icon: '盾', label: '不朽盾' },
}

function metaFor(t) {
  return TYPE_META[t] || { icon: '·', label: t }
}
</script>

<template>
  <view class="timeline">
    <view v-for="(ev, i) in events" :key="i" :class="['tl-item', `tl-${ev.importance}`]">
      <view class="tl-dot">
        <text class="tl-icon">{{ metaFor(ev.event_type).icon }}</text>
      </view>
      <view class="tl-line" v-if="i < events.length - 1"></view>
      <view class="tl-content">
        <view class="tl-top">
          <text class="tl-type">{{ metaFor(ev.event_type).label }}</text>
          <text class="tl-time">{{ formatTime(ev.time) }}</text>
        </view>
        <text class="tl-desc">{{ ev.description }}</text>
      </view>
    </view>
  </view>
</template>

<style scoped>
.timeline {
  display: flex;
  flex-direction: column;
}
.tl-item {
  display: flex;
  align-items: flex-start;
  position: relative;
  padding-bottom: 32rpx;
}
.tl-dot {
  width: 48rpx;
  height: 48rpx;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  font-size: 22rpx;
  font-weight: 800;
  flex-shrink: 0;
  background: var(--bg-card);
  border: 2px solid var(--border);
  z-index: 1;
}
.tl-critical .tl-dot {
  border-color: var(--red);
  background: rgba(248, 81, 73, .08);
}
.tl-high .tl-dot {
  border-color: var(--orange);
  background: rgba(245, 158, 11, .08);
}
.tl-icon {
  font-size: 20rpx;
  font-weight: 800;
}
.tl-line {
  position: absolute;
  left: 23rpx;
  top: 48rpx;
  width: 2px;
  bottom: 0;
  background: var(--border);
}
.tl-content {
  flex: 1;
  margin-left: 24rpx;
  min-width: 0;
}
.tl-top {
  display: flex;
  align-items: center;
  gap: 16rpx;
  margin-bottom: 8rpx;
}
.tl-type {
  font-size: 20rpx;
  font-weight: 700;
  color: var(--text-muted);
  text-transform: uppercase;
  letter-spacing: 0.06em;
}
.tl-time {
  font-size: 24rpx;
  font-weight: 700;
  color: var(--text-muted);
}
.tl-desc {
  font-size: 26rpx;
  color: var(--text-primary);
  line-height: 1.5;
  font-weight: 500;
}
</style>
