<template>
  <BCard class="mb-4 w-100">
    <BCardBody>
      <BRow class="align-items-center text-center text-lg-start">

        <!-- Activity Icon -->
        <BCol cols="auto" class="d-flex align-items-center justify-content-center mb-2 mb-lg-0">
          <div class="activity-category">
            <img v-if="iconUrl" :src="iconUrl" alt="sport icon" />
          </div>
        </BCol>

        <!-- Sport Name & Date -->
        <BCol cols="auto" class="text-lg-start mb-2 mb-lg-0">
          <div class="sport-name">{{ sportName }} - {{ activity.name }}</div>
          <div class="date-text">
            <span>{{ formattedDate }}</span>
            <span v-if="activity.timezone" class="timezone-text">{{ activity.timezone }}</span>
          </div>
        </BCol>

        <!-- Distance -->
        <BCol cols="auto" class="mb-2 mb-lg-0">
          <div class="value">{{ formattedDistance }}</div>
          <div class="label">Distance</div>
        </BCol>

        <!-- Duration -->
        <BCol cols="auto" class="mb-2 mb-lg-0">
          <div class="value">{{ formattedDuration }}</div>
          <div class="label">Duration</div>
        </BCol>

        <!-- Calories -->
        <BCol cols="auto" class="mb-2 mb-lg-0">
          <div class="value">{{ activity.calories || '-' }}</div>
          <div class="label">Calories</div>
        </BCol>

        <!-- Training Load -->
        <BCol cols="auto" class="mb-2 mb-lg-0">
          <div class="value">{{ activity.training_load || '-' }}</div>
          <div class="label">Training Load</div>
        </BCol>

        <!-- RPE -->
        <BCol cols="auto" class="mb-2 mb-lg-0">
          <div class="value">{{ activity.workout_rpe || '-' }}</div>
          <div class="label">RPE</div>
        </BCol>

        <!-- Workout Feel -->
        <BCol cols="auto" class="mb-2 mb-lg-0">
          <div class="value">{{ activity.workout_feel || '-' }}</div>
          <div class="label">Workout Feel</div>
        </BCol>

        <!-- Equipment and Recording Device -->
        <BCol cols="auto" class="ms-auto d-flex align-items-center gap-2">
          <img v-if="equipmentThumbnailUrl" :src="equipmentThumbnailUrl"
            :alt="equipment?.name || 'Activity equipment'" class="equipment-thumbnail" />
          <img v-if="deviceImageUrl" :src="deviceImageUrl" :alt="activity.device || 'Activity device'"
            class="device-thumbnail" @error="onDeviceImageError" />
          <span v-if="activity.device" class="device-name">{{ activity.device }}</span>
        </BCol>

        <!-- Edit Button -->
        <BCol cols="auto" class="d-flex align-items-center gap-2">
          <router-link :to="`/activity/${activity.id}/edit`">
            <BButton variant="primary">Edit</BButton>
          </router-link>
        </BCol>

      </BRow>
    </BCardBody>
  </BCard>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { BCard, BCardBody, BRow, BCol, BButton } from 'bootstrap-vue-next'
import { getEquipmentById } from '@/api/equipment'

const props = defineProps({
  activity: { type: Object, required: true },
  iconUrl: { type: String, default: '' },
  sportName: { type: String, default: '' }
})

const equipment = ref(null)
const apiBaseUrl = import.meta.env.VITE_API_BASE_URL

watch(() => props.activity?.equipment, async (equipmentId) => {
  equipment.value = null
  if (equipmentId === null || equipmentId === undefined || equipmentId === '') return

  try {
    equipment.value = await getEquipmentById(equipmentId)
  } catch (error) {
    console.error('Failed to load activity equipment:', error)
  }
}, { immediate: true })

const equipmentThumbnailUrl = computed(() =>
  equipment.value?.photo
    ? `${apiBaseUrl}/images/equipment/thumbs/${equipment.value.photo}`
    : ''
)

const formattedDate = computed(() => {
  if (props.activity.date) {
    return new Date(props.activity.date).toLocaleString("en-CA", { timeZone: props.activity.timezone || "UTC" } )
  }
  return ''
})

const deviceImageUrl = computed(() => {
  const device = String(props.activity.device || '').toLowerCase()
  if (device.includes('fitbit')) return '/devices/fitbit.svg'
  if (device.includes('rouvy')) return '/devices/rouvy.svg'
  if (device.includes('zwift')) return '/devices/zwift.svg'
  if (device.includes('965')) return '/devices/forerunner965.png'
  if (device.includes('305')) return '/devices/forerunner-305.png'
  if (device.includes('500')) return '/devices/edge-500.png'
  if (device.includes('530')) return '/devices/edge-530.png'
  if (device.includes('5s')) return '/devices/fenix-5s.png'
  if (device.includes('garmin')) return '/devices/garmin.svg'
  return props.activity.device ? '/devices/device.svg' : ''
})

const onDeviceImageError = (event) => {
  event.currentTarget.src = '/devices/device.svg'
}

const formattedDistance = computed(() => {
  if (props.activity.distance && props.activity.distance > 0) {
    return parseFloat(props.activity.distance).toFixed(1) + ' km'
  }
  return '-'
})

const formattedDuration = computed(() => {
  const secs = props.activity.duration || 0
  const h = Math.floor(secs / 3600)
  const m = Math.floor((secs % 3600) / 60)
  const s = secs % 60
  return [h, m, s].map(v => String(v).padStart(2, '0')).join(':')
})
</script>

<style scoped>
.activity-category img {
  width: 48px;
  display: block;
  margin: 0 auto;
}

.sport-name {
  font-size: 1.5rem;
  font-weight: 600;
}

.date-text {
  font-size: 0.9rem;
  color: #555;
}

.timezone-text {
  font-size: 0.8rem;
  color: #888;
  display: block;
}

.equipment-thumbnail,
.device-thumbnail {
  width: 88px;
  height: 88px;
  object-fit: contain;
  border-radius: 8px;
  background: #f4f6f8;
}

.device-name {
  max-width: 180px;
  font-size: 0.85rem;
  color: #555;
}

.value {
  font-size: 1.5rem;
  font-weight: normal;
}

.label {
  font-size: 0.9rem;
  color: #666;
}
</style>
