<template>
  <BContainer fluid class="h-100 p-4 overflow-auto">
    <BRow class="h-100 g-3">
      <BCol cols="12" lg="8" class="overflow-auto" style="max-height: calc(100vh - 150px)">
        <div class="d-flex flex-column gap-3">
          <BCard class="h-100 shadow-sm">
            <BCardBody>
              <!-- FullCalendar with options -->
              <FullCalendar ref="calendarRef" :options="calendarOptions" />
            </BCardBody>
          </BCard>
        </div>
      </BCol>
      <BCol cols="12" lg="4" class="d-flex flex-column overflow-auto gap-3">
        <TrainingLoadCard v-if="!isLoadingActivities" :key="currentCalendarDate.toISOString()" :activities="activities2"
          :month="currentCalendarDate" />
        <WeeklyTrainingCard v-if="!isLoadingActivities && activities2.length" :key="activities2.length"
          :activities="activities2" :month="currentCalendarDate" :sportNames="sportNames"
          :sportColours="sportColours" />
        <TrainingStatusTimelineCard :month="currentCalendarDate" />
      </BCol>
    </BRow>
  </BContainer>
</template>

<script setup lang="ts">
import { ref, onMounted, computed, watch, nextTick } from 'vue'
import FullCalendar from '@fullcalendar/vue3'
import dayGridPlugin from '@fullcalendar/daygrid'
import interactionPlugin from '@fullcalendar/interaction'
import bootstrapPlugin from '@fullcalendar/bootstrap'
import TrainingLoadCard from '@/components/ui/TrainingLoadCard.vue'
import WeeklyTrainingCard from '@/components/ui/WeeklyTrainingCard.vue'
import TrainingStatusTimelineCard from '@/components/ui/TrainingStatusTimelineCard.vue'
import { useRouter, useRoute } from 'vue-router'
import { BContainer, BRow, BCol } from 'bootstrap-vue-next'

// --- State Management ---
const router = useRouter()
const route = useRoute()
const apiBaseUrl = import.meta.env.VITE_API_BASE_URL

const activities2 = ref([])
const calendarEvents = ref([]); // Create a separate ref for events
const healthRecords = ref([])
// Try to restore previously-selected calendar month from localStorage

const getMonthFromRoute = () => {
  const m = route.query.month as string

  if (!m) {
    const now = new Date()
    return new Date(now.getFullYear(), now.getMonth(), 1)
  }

  const [year, month] = m.split('-').map(Number)

  if (!year || !month) {
    const now = new Date()
    return new Date(now.getFullYear(), now.getMonth(), 1)
  }

  return new Date(year, month - 1, 1)
}

const toMonthString = (date: Date) => {
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, '0')
  return `${y}-${m}`
}

const currentCalendarDate = ref(getMonthFromRoute())
const calendarRef = ref(null)
const programmaticNavigation = ref(false)
const sportsLoaded = ref(false)
const sportIcons = ref<Record<number, string>>({})
const pendingRange = ref<{ start: Date; end: Date } | null>(null)
const sportNames = ref<Record<number, string>>({})
const sportColours = ref<Record<number, string>>({})

// --- Logic: Fetch Sports Meta ---
const loadSports = async () => {
  try {
    const res = await fetch(`${apiBaseUrl}sports`)
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    const sports = await res.json()

    sportIcons.value = sports.reduce((map: any, s: any) => {
      map[s.id] = s.icon || ''
      return map
    }, {})

    sportColours.value = sports.reduce((map: any, s: any) => {
      // Map API "colour" (or "color") to our proper "sportColours" variable
      map[s.id] = s.colour || s.color || '#cccccc';
      return map;
    }, {});

    sportNames.value = sports.reduce((map: any, s: any) => {
      map[s.id] = s.name
      return map
    }, {})

    sportsLoaded.value = true

    // Process any range that was requested while sports were loading
    if (pendingRange.value) {
      const { start, end } = pendingRange.value
      pendingRange.value = null
      await fetchActivities(start, end)
      await fetchHealthRecords(start, end)
    }




  } catch (err) {
    console.error('Failed to load sports', err)
  }
}

const isLoadingActivities = ref(false)

// --- Logic: Fetch Activities (Current Month + 30 Day Buffer) ---
const fetchActivities = async (start, end) => {
  isLoadingActivities.value = true

  try {
    const bufferStart = new Date(start)
    bufferStart.setDate(bufferStart.getDate() - 30)

    const startStr = toLocalDateString(bufferStart)
    const endStr = toLocalDateString(end)

    const res = await fetch(`${apiBaseUrl}activities?start=${startStr}&end=${endStr}`)
    const allActivities = await res.json()

    // ✅ Build data FIRST (no partial updates)
    const newActivities = allActivities.map(a => ({
      ...a,
      normalizedDate: formatActivityDateToISO(a)
    }))

    const newEvents = allActivities.map((a) => {
      const cleanDate = formatActivityDateToISO(a)
      const iconName = sportIcons.value[a.sport] || ''
      const iconUrl = iconName ? `/icons/${iconName}` : ''

      return {
        title: a.name || 'Activity',
        start: cleanDate,
        allDay: true,
        extendedProps: { iconUrl, activity: a }
      }
    })

    // ✅ Single atomic update
    activities2.value = newActivities
    calendarEvents.value = newEvents

  } catch (err) {
    console.error('Failed to load activities', err)
  } finally {
    isLoadingActivities.value = false
  }
}

// --- Logic: Fetch Health Records for visible range ---
const fetchHealthRecords = async (start, end) => {
  try {
    const bufferStart = new Date(start)
    bufferStart.setDate(bufferStart.getDate() - 30)

    const startStr = toLocalDateString(bufferStart)
    const endStr = toLocalDateString(end)

    const res = await fetch(`${apiBaseUrl}health_records?start=${startStr}&end=${endStr}`)
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    const all = await res.json()

    // Normalize date to YYYY-MM-DD for easy matching
    const mapped = all.map(r => ({ ...r, date_iso: formatToISO(r.date) }))
    healthRecords.value = mapped
  } catch (err) {
    console.error('Failed to load health records', err)
  }
}

const isInitialLoad = ref(true)

// --- Calendar Event Handlers ---
const handleDatesSet = async (arg) => {
  if (programmaticNavigation.value) return;

  const api = calendarRef.value?.getApi?.()
  if (!api) return

  const current = api.getDate()
  currentCalendarDate.value = new Date(
    current.getFullYear(),
    current.getMonth(),
    1
  )
  const monthStr = toMonthString(current)

  // ✅ Only update router if needed
  if (route.query.month !== monthStr) {
    router.replace({
      query: {
        ...route.query,
        month: monthStr
      }
    })
  }

  if (!sportsLoaded.value) {
    pendingRange.value = { start: arg.start, end: arg.end }
    return
  }

  await fetchActivities(arg.start, arg.end)
  await fetchHealthRecords(arg.start, arg.end)
}

const handleEventClick = (clickInfo: any) => {
  const activity = clickInfo.event.extendedProps.activity

  if (activity) {
    router.push({
      name: 'activity',
      params: { id: activity.id },
      query: route.query
    })
  }
}

const renderEvent = (arg: any) => {
  const icon = arg.event.extendedProps.iconUrl
  const text = arg.event.title
  if (icon) {
    return {
      html: `<img src="${icon}" style="width:16px;height:16px;vertical-align:middle;margin-right:4px;"/>${text}`,
    }
  }
  return { html: text }
}

// --- Calendar Configuration ---
const calendarOptions = computed(() => ({
  plugins: [dayGridPlugin, interactionPlugin, bootstrapPlugin],
  themeSystem: 'bootstrap',
  // Ensure FullCalendar starts at the persisted month (or today's month)
  initialDate: getMonthFromRoute(),
  initialView: 'dayGridMonth',
  showNonCurrentDates: false,
  fixedWeekCount: false,
  //height: 'auto',
  headerToolbar: {
    left: 'prev,next today prevYear,nextYear',
    center: 'title',
    right: 'dayGridMonth,dayGridYear',
  },
  // FullCalendar will now reactively update when calendarEvents changes
  events: calendarEvents.value,
  datesSet: handleDatesSet,
  eventClick: handleEventClick,
  eventContent: renderEvent,
  buttonText: { prev: '‹', next: '›', prevYear: '«', nextYear: '»' },
}));

onMounted(() => {
  loadSports()
})

// Ensure the FullCalendar view follows the persisted month when available.
// `initialDate` is only used on first render; use the calendar API to navigate
// when `currentCalendarDate` changes or once on mount.
onMounted(async () => {
  await nextTick()

  const api = calendarRef.value?.getApi?.()
  if (!api) return

  const routeDate = getMonthFromRoute()
  const currentMonth = computed(() => getMonthFromRoute())

  programmaticNavigation.value = true
  api.gotoDate(routeDate)
  await nextTick()
  programmaticNavigation.value = false
  // After programmatic navigation, ensure current view is populated
  try {
    const current = api.getDate()
    const viewStart = new Date(current.getFullYear(), current.getMonth(), 1)
    const viewEnd = new Date(current.getFullYear(), current.getMonth() + 1, 0)
    if (sportsLoaded.value) {
      await fetchActivities(viewStart, viewEnd)
      await fetchHealthRecords(viewStart, viewEnd)
    } else {
      pendingRange.value = { start: viewStart, end: viewEnd }
    }
  } catch (err) {
    console.error('Failed to populate initial calendar range', err)
  }
})

const toLocalDateString = (date: Date) => {
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

const formatToISO = (dateStr: string) => {
  if (!dateStr) return '';
  const d = new Date(dateStr);
  // Health records and non-activity dates remain UTC/date-only safe here.
  return d.toISOString().split('T')[0];
};

const formatActivityDateToISO = (activity: any) => {
  if (!activity?.date) return '';

  try {
    const parts = new Intl.DateTimeFormat('en-CA', {
      timeZone: activity.timezone || 'UTC',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit'
    }).formatToParts(new Date(activity.date));

    const values = Object.fromEntries(parts.map(part => [part.type, part.value]));
    return `${values.year}-${values.month}-${values.day}`;
  } catch (error) {
    console.warn('Invalid activity timezone, falling back to UTC:', activity.timezone, error);
    return new Date(activity.date).toISOString().split('T')[0];
  }
};

// Render health records into the calendar DOM after they are loaded.
const renderHealthRecordsToDOM = () => {
  // remove existing containers to avoid duplicates
  document.querySelectorAll('.health-records').forEach(el => el.remove())

  healthRecords.value.forEach(rec => {
    const dateKey = rec.date_iso
    if (!dateKey) return

    // FullCalendar day cells have a data-date attribute on the td
    const cell = document.querySelector(`[data-date="${dateKey}"]`)
    if (!cell) return

    // Ensure cell is positioned, then place container absolutely at the bottom
    const dayContent = (cell.querySelector('.fc-daygrid-day-bottom') || cell)
    const parent = cell
    if (parent && getComputedStyle(parent).position === 'static') {
      parent.style.position = 'relative'
    }

    const container = document.createElement('div')
    container.className = 'health-records'
    container.style.fontSize = '0.78rem'
    container.style.position = 'absolute'
    container.style.left = '4px'
    container.style.right = '4px'
    container.style.bottom = '4px'
    container.style.display = 'flex'
    container.style.flexDirection = 'column'
    container.style.gap = '2px'
    container.style.pointerEvents = 'auto'

    const item = document.createElement('div')
    item.textContent = rec.description || rec.summary || rec.type || 'Health'
    item.title = rec.description || rec.summary || ''
    item.style.whiteSpace = 'nowrap'
    item.style.overflow = 'hidden'
    item.style.textOverflow = 'ellipsis'
    item.style.cursor = 'pointer'
    item.style.color = '#2b6cb0'
    item.style.background = 'transparent'
    item.onclick = (e) => {
      e.stopPropagation()
      router.push({ name: 'health', params: { id: rec.id }, query: route.query })
    }

    container.appendChild(item)
    dayContent.appendChild(container)
  })
}

// When healthRecords change, render them into the calendar.
watch(healthRecords, async () => {
  await nextTick()
  renderHealthRecordsToDOM()
}, { deep: true })
</script>

<style scoped>
.calendar-widget {
  /* make calendar larger and centred */
  width: 40vw;
  max-width: 1200px;
  /* optional cap */
  margin: 0 auto;
  /* centre horizontally */
}


/* Fix Calendar Borders and Grid Lines */
:deep(.fc-theme-bootstrap) {
  border: 1px solid #dee2e6 !important;
  /* Adds the missing outer borders */
}

:deep(.fc-scrollgrid) {
  border: 1px solid #dee2e6 !important;
}

:deep(.fc-scroller) {
  overflow: visible !important;
  height: auto !important;
}

:deep(.fc-col-header) {
  margin-right: 0 !important;
  width: 100% !important;
}

/* Ensure vertical and horizontal grid lines are visible */
:deep(.fc-td),
:deep(.fc-th),
:deep(.fc-scrollgrid-sync-table td),
:deep(.fc-col-header-cell) {
  border: 1px solid #dee2e6 !important;
}

/* Fix the header (Day names) borders */
:deep(.fc-col-header) {
  border-bottom: 2px solid #dee2e6 !important;
}

/* Remove any stray double-borders on the right */
:deep(.fc-scrollgrid-section-sticky > td) {
  border-right: none !important;
}

.fc-daygrid-event-harness.health-records {
    margin-top: auto; /* Pushes the element to the bottom of the flex container */
    margin-bottom: 4px;
}

/* Ensure the day cell uses flex layout to allow the margin-top trick to work */
.fc-daygrid-day-events {
    display: flex;
    flex-direction: column;
    height: 100%;
}
</style>
