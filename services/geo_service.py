"""
AttendEase - GPS Geofencing Service
Verifies that students are physically present inside the classroom radius
before allowing attendance check-in.
"""

import math


# Default geofence radius in meters
DEFAULT_RADIUS_METERS = 50

# Pre-configured campus locations (classroom_id → coordinates)
# Faculty can also set custom coordinates when creating a session
CAMPUS_LOCATIONS = {
    "lab_4b": {"lat": 23.0225, "lon": 72.5714, "name": "Lab 4B - CS Block"},
    "hall_201": {"lat": 23.0228, "lon": 72.5718, "name": "Hall 201 - Main Building"},
    "seminar_a": {"lat": 23.0230, "lon": 72.5710, "name": "Seminar Hall A"},
    "room_303": {"lat": 23.0222, "lon": 72.5720, "name": "Room 303 - Math Block"},
}


def haversine_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """
    Calculate the great-circle distance between two GPS coordinates.
    Returns distance in meters.
    """
    R = 6_371_000  # Earth's radius in meters

    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    a = (math.sin(delta_phi / 2) ** 2 +
         math.cos(phi1) * math.cos(phi2) *
         math.sin(delta_lambda / 2) ** 2)

    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))

    return R * c


def is_within_geofence(
    student_lat: float,
    student_lon: float,
    classroom_lat: float,
    classroom_lon: float,
    radius_meters: float = DEFAULT_RADIUS_METERS
) -> tuple:
    """
    Check if the student is within the allowed geofence radius.

    Returns:
        (is_inside: bool, distance_meters: float, message: str)
    """
    distance = haversine_distance(student_lat, student_lon, classroom_lat, classroom_lon)
    distance_rounded = round(distance, 1)

    if distance <= radius_meters:
        return True, distance_rounded, f"Location verified! You are {distance_rounded:.0f}m from the classroom (within {radius_meters}m radius)."
    else:
        return False, distance_rounded, f"You are {distance_rounded:.0f}m from the classroom. You must be within {radius_meters}m to mark attendance."


def get_geolocation_component(classroom_lat: float, classroom_lon: float, radius_m: float = DEFAULT_RADIUS_METERS) -> str:
    """
    Returns an HTML/JavaScript component that:
    1. Requests the browser's GPS location
    2. Calculates distance to the classroom
    3. Shows a visual verification status card

    The component displays the result visually. The coordinates are also
    stored in the page for server-side validation.
    """
    return f"""
    <div id="geo-status" style="
        border-radius: 16px;
        padding: 20px 24px;
        font-family: 'Plus Jakarta Sans', -apple-system, sans-serif;
        margin: 8px 0;
        transition: all 0.3s ease;
        background: #F6FAF5;
        border: 1px solid #C8D9C5;
    ">
        <div id="geo-loading" style="text-align:center;">
            <div style="font-size: 28px; margin-bottom: 8px;">📡</div>
            <div style="font-weight: 700; color: #1E382B; font-size: 14px;">Verifying Your Location...</div>
            <div style="color: #69786E; font-size: 12px; margin-top: 4px;">Please allow location access when prompted.</div>
        </div>
        <div id="geo-result" style="display: none;">
            <div style="display: flex; align-items: center; gap: 12px;">
                <div id="geo-icon" style="font-size: 32px;">📍</div>
                <div style="flex-grow: 1;">
                    <div id="geo-title" style="font-weight: 700; font-size: 15px; color: #1E382B;"></div>
                    <div id="geo-detail" style="font-size: 12.5px; color: #69786E; margin-top: 2px;"></div>
                </div>
                <div id="geo-badge" style="
                    font-size: 11px; font-weight: 700; padding: 4px 12px;
                    border-radius: 100px;
                "></div>
            </div>
        </div>
        <div id="geo-error" style="display: none; text-align: center;">
            <div style="font-size: 28px; margin-bottom: 8px;">⚠️</div>
            <div id="geo-error-msg" style="font-weight: 600; color: #B45309; font-size: 13px;"></div>
        </div>
    </div>

    <input type="hidden" id="geo-lat" value="" />
    <input type="hidden" id="geo-lon" value="" />
    <input type="hidden" id="geo-verified" value="false" />

    <script>
    (function() {{
        const classLat = {classroom_lat};
        const classLon = {classroom_lon};
        const radiusM = {radius_m};

        function haversine(lat1, lon1, lat2, lon2) {{
            const R = 6371000;
            const toRad = (d) => d * Math.PI / 180;
            const dLat = toRad(lat2 - lat1);
            const dLon = toRad(lon2 - lon1);
            const a = Math.sin(dLat/2) * Math.sin(dLat/2) +
                      Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) *
                      Math.sin(dLon/2) * Math.sin(dLon/2);
            return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1-a));
        }}

        function showResult(inside, distance) {{
            document.getElementById('geo-loading').style.display = 'none';
            document.getElementById('geo-result').style.display = 'block';

            const statusDiv = document.getElementById('geo-status');
            const icon = document.getElementById('geo-icon');
            const title = document.getElementById('geo-title');
            const detail = document.getElementById('geo-detail');
            const badge = document.getElementById('geo-badge');

            if (inside) {{
                statusDiv.style.background = '#E8F5E9';
                statusDiv.style.borderColor = '#2E7D32';
                icon.textContent = '✅';
                title.textContent = 'Location Verified — Inside Classroom Zone';
                detail.textContent = 'You are ' + Math.round(distance) + 'm from the classroom (within ' + radiusM + 'm radius)';
                badge.textContent = 'VERIFIED';
                badge.style.background = '#E8F5E9';
                badge.style.color = '#2E7D32';
                badge.style.border = '1px solid #C8E6C9';
                document.getElementById('geo-verified').value = 'true';
            }} else {{
                statusDiv.style.background = '#FEF3C7';
                statusDiv.style.borderColor = '#D97706';
                icon.textContent = '❌';
                title.textContent = 'Outside Classroom Zone';
                detail.textContent = 'You are ' + Math.round(distance) + 'm away. Must be within ' + radiusM + 'm to verify.';
                badge.textContent = 'NOT IN RANGE';
                badge.style.background = '#FEF3C7';
                badge.style.color = '#B45309';
                badge.style.border = '1px solid #FDE68A';
                document.getElementById('geo-verified').value = 'false';
            }}
        }}

        function showError(msg) {{
            document.getElementById('geo-loading').style.display = 'none';
            document.getElementById('geo-error').style.display = 'block';
            document.getElementById('geo-error-msg').textContent = msg;
        }}

        if (!navigator.geolocation) {{
            showError('Geolocation is not supported by your browser.');
        }} else {{
            navigator.geolocation.getCurrentPosition(
                function(pos) {{
                    const lat = pos.coords.latitude;
                    const lon = pos.coords.longitude;
                    document.getElementById('geo-lat').value = lat;
                    document.getElementById('geo-lon').value = lon;

                    const dist = haversine(lat, lon, classLat, classLon);
                    showResult(dist <= radiusM, dist);
                }},
                function(err) {{
                    let msg = 'Location access denied. Please enable location permissions.';
                    if (err.code === 2) msg = 'Location unavailable. Please try again.';
                    if (err.code === 3) msg = 'Location request timed out. Please try again.';
                    showError(msg);
                }},
                {{ enableHighAccuracy: true, timeout: 15000, maximumAge: 0 }}
            );
        }}
    }})();
    </script>
    """

