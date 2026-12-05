import math
from datetime import datetime
from ..models import Climb
            
def grade_stats(track):
    if isinstance(track, dict): 
        iterable = track.values()
    else:
        iterable = track

    values = []

    for p in iterable:
        if not isinstance(p, dict):
            continue

        g = p.get("grade_smooth", None)
        if isinstance(g, (int, float)):
            values.append(g)

    if not values:
        return None, None

    values.sort()

    n = len(values)
    low = values[int(n * 0.02)]
    high = values[int(n * 0.98)]

    return round(low, 2), round(high, 2)

# --- Enhanced Grade Computation ---
def compute_and_smooth_grades(records, window_meters=20):
    """
    Computes point-to-point grades and applies a robust distance-based
    smoothing window to isolate sharp, micro-climbing efforts accurately.
    """
    n = len(records)
    if n < 2:
        return

    # Parser-level fallback: some old TCX files omit DistanceMeters. Reconstruct
    # these values from coordinates so all downstream grade calculations are numeric.
    cumulative_distance = 0.0
    previous_record = None
    for record in records:
        if record.distance is not None:
            cumulative_distance = float(record.distance)
        elif previous_record is not None:
            if (record.position_lat is not None and record.position_long is not None
                    and previous_record.position_lat is not None
                    and previous_record.position_long is not None):
                segment_distance = haversine(
                    previous_record.position_lat,
                    previous_record.position_long,
                    record.position_lat,
                    record.position_long,
                )
                cumulative_distance += segment_distance
            record.distance = cumulative_distance
        else:
            record.distance = 0.0
            cumulative_distance = 0.0

        previous_record = record

    # 1. Compute raw point-to-point metrics
    for i in range(1, n):
        prev, curr = records[i-1], records[i]
        if all([prev.position_lat, prev.position_long, curr.position_lat, curr.position_long,
                prev.enhanced_altitude, curr.enhanced_altitude]):
            
            dist = haversine(prev.position_lat, prev.position_long, curr.position_lat, curr.position_long)
            if dist > 0:
                curr.grade = ((curr.enhanced_altitude - prev.enhanced_altitude) / dist) * 100
                curr.grade_bucket = grade_bucket(curr.grade)


    # 2. Distance-based smoothing (Ensures granular profile stability)
    for i in range(n):
        curr = records[i]
        if curr.distance is None or curr.enhanced_altitude is None:
            continue

        # Older TCX files may omit DistanceMeters or altitude on individual
        # trackpoints. Find the next usable record instead of subtracting None.
        j = i
        fallback_j = None
        while j < n - 1:
            j += 1
            target = records[j]
            if target.distance is None or target.enhanced_altitude is None:
                continue

            delta_dist = target.distance - curr.distance
            if delta_dist >= window_meters:
                break

            fallback_j = j
        else:
            j = fallback_j if fallback_j is not None else i

        target = records[j]
        if target.distance is not None and target.enhanced_altitude is not None:
            delta_dist = target.distance - curr.distance
            delta_alt = target.enhanced_altitude - curr.enhanced_altitude

            if delta_dist > 1.5:
                curr.grade_smooth = max(-30.0, min(35.0, (delta_alt / delta_dist) * 100))
            else:
                curr.grade_smooth = curr.grade if curr.grade is not None else 0.0
        else:
            curr.grade_smooth = curr.grade if curr.grade is not None else 0.0


# --- Climb Identification and Categorization Routine ---
def determine_climb_category(length_m, avg_grade_pct):
    if length_m < 500 or avg_grade_pct < 3.0:
        return "Uncategorized"
    
    score = length_m * avg_grade_pct
    if score >= 80000: return "HC (Hors Catégorie)"
    elif score >= 64000: return "Category 1"
    elif score >= 32000: return "Category 2"
    elif score >= 16000: return "Category 3"
    elif score >= 8000: return "Category 4"
    return "Uncategorized"


def extract_activity_climbs(activity, termination_buffer_m=50, segment_mode="climb"):
    """
    Scans the track array inside an Activity object, isolates sustained climbs,
    and updates the activity object with fully calculated Climb dataclasses.
    """
    track = activity.track
    n = len(track)
    if n < 2:
        return

    if segment_mode == "both":
        extract_activity_climbs(activity, termination_buffer_m, "climb")
        extract_activity_climbs(activity, termination_buffer_m, "descent")
        activity.climbs.sort(key=lambda segment: segment.start_index)
        return

    in_climb = False
    climb_start_idx = None
    flat_distance_accumulator = 0.0

    for i in range(1, n):
        curr, prev = track[i], track[i-1]
        if curr.distance is None or curr.grade_smooth is None or prev.distance is None:
            continue

        dist_delta = curr.distance - prev.distance

        if segment_mode == "climb":
            if not in_climb:
                # Trigger: Sustained kick starting above 3.5%
                if curr.grade_smooth >= 3.5:
                    in_climb = True
                    climb_start_idx = i
                    flat_distance_accumulator = 0.0
            else:
                # Accumulate flat/descending segments inside the active climb tracking loop
                if curr.grade_smooth < 1.5:
                    flat_distance_accumulator += dist_delta
                else:
                    flat_distance_accumulator = 0.0

                # Termination sequence check
                if flat_distance_accumulator >= termination_buffer_m or i == n - 1:
                    # Wind back index to strip trailing flat/descent noise out of the segment calculations
                    end_idx = i
                    while end_idx > climb_start_idx:
                        end_distance = track[end_idx].distance
                        start_distance = track[i].distance
                        if end_distance is None or start_distance is None:
                            end_idx -= 1
                            continue
                        if (start_distance - end_distance) < flat_distance_accumulator:
                            if track[end_idx].grade_smooth is not None and track[end_idx].grade_smooth >= 1.5:
                                break
                            end_idx -= 1
                        else:
                            break

                    start_rec, end_rec = track[climb_start_idx], track[end_idx]
                    total_dist = end_rec.distance - start_rec.distance
                    total_gain = end_rec.enhanced_altitude - start_rec.enhanced_altitude
                    avg_grade = (total_gain / total_dist) * 100 if total_dist > 0 else 0.0

                    # Check if it satisfies standard definitions (500m length baseline)
                    if total_dist >= 500.0 and total_gain >= 15.0:
                        climb_records = track[climb_start_idx:end_idx + 1]
                        
                        # Capture maximum grade of the climb accurately using your smoothed data
                        max_grade = max((r.grade_smooth for r in climb_records if r.grade_smooth is not None), default=0.0)
                        category = determine_climb_category(total_dist, avg_grade)

                        activity.climbs.append(Climb(
                            start_index=climb_start_idx,
                            end_index=end_idx,
                            start_timestamp=start_rec.timestamp,
                            end_timestamp=end_rec.timestamp,
                            distance_m=round(total_dist, 1),
                            elevation_gain_m=round(total_gain, 1),
                            avg_grade_pct=round(avg_grade, 2),
                            max_grade_pct=round(max_grade, 1),
                            climb_score=round(total_dist * avg_grade, 1),
                            category=category,
                            kind="climb"
                        ))

                    # Reset status flags
                    in_climb = False
                    climb_start_idx = None
                    flat_distance_accumulator = 0.0

        elif segment_mode == "descent":
            if not in_climb:
                # Trigger: Sustained descent below -3.5%
                if curr.grade_smooth <= -3.5:
                    in_climb = True
                    climb_start_idx = i
                    flat_distance_accumulator = 0.0
            else:
                # Accumulate flat/ascending segments inside the active descent tracking loop
                if curr.grade_smooth > -1.5:
                    flat_distance_accumulator += dist_delta
                else:
                    flat_distance_accumulator = 0.0

                # Termination sequence check
                if flat_distance_accumulator >= termination_buffer_m or i == n - 1:
                    # Wind back index to strip trailing flat/ascend noise out of the segment calculations
                    end_idx = i
                    while end_idx > climb_start_idx:
                        end_distance = track[end_idx].distance
                        start_distance = track[i].distance
                        if end_distance is None or start_distance is None:
                            end_idx -= 1
                            continue
                        if (start_distance - end_distance) < flat_distance_accumulator:
                            if track[end_idx].grade_smooth is not None and track[end_idx].grade_smooth <= -1.5:
                                break
                            end_idx -= 1
                        else:
                            break

                    start_rec, end_rec = track[climb_start_idx], track[end_idx]
                    total_dist = end_rec.distance - start_rec.distance
                    total_gain = end_rec.enhanced_altitude - start_rec.enhanced_altitude
                    avg_grade = (total_gain / total_dist) * 100 if total_dist > 0 else 0.0

                    # Check if it satisfies standard definitions (500m length baseline)
                    if total_dist >= 500.0 and total_gain <= -15.0:
                        climb_records = track[climb_start_idx:end_idx + 1]
                        
                        # Capture minimum grade of the descent accurately using your smoothed data
                        min_grade = min((r.grade_smooth for r in climb_records if r.grade_smooth is not None), default=0.0)
                        category = "Descent"

                        activity.climbs.append(Climb(
                            start_index=climb_start_idx,
                            end_index=end_idx,
                            start_timestamp=start_rec.timestamp,
                            end_timestamp=end_rec.timestamp,
                            distance_m=round(total_dist, 1),
                            elevation_gain_m=round(abs(total_gain), 1),
                            avg_grade_pct=round(avg_grade, 2),
                            max_grade_pct=round(min_grade, 1),
                            climb_score=round(total_dist * abs(avg_grade), 1),
                            category=category,
                            kind="descent"
                        ))

                    # Reset status flags
                    in_climb = False
                    climb_start_idx = None
                    flat_distance_accumulator = 0.0

    # Sync summary global activity fields
    all_grades = [r.grade_smooth for r in track if r.grade_smooth is not None]
    if all_grades:
        activity.grade_max = round(max(all_grades), 1)
        activity.grade_min = round(min(all_grades), 1)


def haversine(lat1, lon1, lat2, lon2):
    R = 6371000  # metres

    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)

    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)

    a = (math.sin(dphi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    )

    return 2 * R * math.atan2(math.sqrt(a), math.sqrt(1 - a))

def grade_bucket(g):
    if g is None:
        return None
    if g < -10:
        return "<-10%"
    elif g < -5:
        return "-10% to -5%"
    elif g < 0:
        return "-5% to 0%"
    elif g < 3:
        return "0% to 3%"
    elif g < 6:
        return "3% to 6%"
    elif g < 9:
            return "6% to 9%"
    elif g < 12:
            return "9% to 12%"
    elif g < 15:
            return "12% to 15%"
    else:
        return ">15%"
