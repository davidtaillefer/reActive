<template>
  <MetricCard 
    title="Weekly Training" 
    icon="i-bi-bar-chart-steps" 
    icon-color="text-success"
    value1=""
    unit1=""
    value2=""
    unit2=""
  >
    <!-- Use a key to force re-render when data length changes -->
    <Bar 
      v-if="chartData.datasets.length > 0" 
      :data="chartData" 
      :options="chartOptions" 
      :key="chartData.datasets.length"
    />
    <div v-else class="text-center p-5 text-muted">
      No training data for this month.
    </div>
  </MetricCard>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Bar } from 'vue-chartjs'
import { Chart as ChartJS, Title, Tooltip, Legend, BarElement, CategoryScale, LinearScale } from 'chart.js'
import MetricCard from './MetricCard.vue'

ChartJS.register(Title, Tooltip, Legend, BarElement, CategoryScale, LinearScale)

const props = defineProps({
  activities: { type: Array, required: true },
  month: { type: Date, required: true },
  sportNames: { type: Object, default: () => ({}) },
  sportColours: { type: Object, default: () => ({}) }
})

// Format activity date to ISO string in the activity's timezone
const formatActivityDateToISO = (activity: any) => {
  if (!activity?.date) return ''

  try {
    const parts = new Intl.DateTimeFormat('en-CA', {
      timeZone: activity.timezone || 'UTC',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit'
    }).formatToParts(new Date(activity.date))

    const values = Object.fromEntries(parts.map(part => [part.type, part.value]))
    return `${values.year}-${values.month}-${values.day}`
  } catch {
    return new Date(activity.date).toISOString().split('T')[0]
  }
}

// Helper: Get 'MMM DD' of the Sunday at the start of the activity week.
// Construct from the timezone-normalized date to avoid local-DST shifts.
const getWeekLabel = (dateISO: string) => {
  const d = new Date(`${dateISO}T12:00:00Z`)
  const day = d.getUTCDay()
  d.setUTCDate(d.getUTCDate() - day)
  return d.toLocaleDateString('en-CA', {
    timeZone: 'UTC',
    month: 'short',
    day: 'numeric'
  })
}

const chartData = computed(() => {
  const currentMonth = props.month.getMonth();
  const currentYear = props.month.getFullYear();
  
  // 1. Filter: Only activities belonging to the visible month
  const monthlyActivities = props.activities.filter((act: any) => {
    const dateISO = formatActivityDateToISO(act)
    if (!dateISO) return false
    const [year, month] = dateISO.split('-').map(Number)
    return month - 1 === currentMonth && year === currentYear
  });

  const weeklyData: Record<string, Record<number, number>> = {};
  const uniqueSports = new Set<number>();

  // 2. Group by Week (Monday start) and Sport ID
  monthlyActivities.forEach((act: any) => {
    const dateISO = formatActivityDateToISO(act);
    const label = getWeekLabel(dateISO);
    const sportId = act.sport;
    const hours = (act.duration || 0) / 3600;

    if (!weeklyData[label]) weeklyData[label] = {};
    weeklyData[label][sportId] = (weeklyData[label][sportId] || 0) + hours;
    uniqueSports.add(sportId);
  });

  // 3. Sort labels chronologically
  const sortedLabels = Object.keys(weeklyData).sort((a, b) => 
    new Date(a + ' ' + currentYear).getTime() - new Date(b + ' ' + currentYear).getTime()
  );

  // 4. Map to Datasets using sportColours
  const datasets = Array.from(uniqueSports).map(sportId => ({
    label: props.sportNames[sportId] || `Sport ${sportId}`,
    data: sortedLabels.map(label => weeklyData[label][sportId] || 0),
    backgroundColor: props.sportColours[sportId] || '#cccccc', // ✅ Use proper spelling
    stack: 'Stack 0',
  }));

  return { labels: sortedLabels, datasets };
})

const chartOptions = {
  responsive: true,
  maintainAspectRatio: false,
  scales: {
    x: { stacked: true },
    y: { 
      stacked: true, 
      beginAtZero: true,
      title: { display: true, text: 'Hours' }
    }
  }
}
</script>
