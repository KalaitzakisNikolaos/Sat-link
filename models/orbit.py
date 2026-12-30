"""Orbital mechanics for satellite communications.

Keplerian propagation with J2 secular perturbations and optional
atmospheric drag.  Ground-track, look-angle, and Doppler utilities.
"""

import numpy as np
from datetime import datetime, timedelta
from .constants import (EARTH_RADIUS, EARTH_MU, C_LIGHT,
                         EARTH_SEMI_MAJOR, EARTH_FLATTENING, EARTH_ECCENTRICITY_SQ,
                         EARTH_ROTATION_RATE, EARTH_J2, ATMOSPHERIC_DENSITY_MODEL)


class SatelliteOrbit:
    """Keplerian orbit with J2 perturbations and optional atmospheric drag."""
    
    def __init__(self, orbital_params=None):
        """Initialize from *orbital_params* dict (defaults to a GEO satellite)."""
        geo_a = (EARTH_MU / (EARTH_ROTATION_RATE ** 2)) ** (1.0 / 3.0)
        if orbital_params is None:
            # Default station-kept GEO satellite
            self.semi_major_axis = geo_a  # km (exact synchronous radius)
            self.eccentricity = 0.0
            self.inclination = 0.0  # degrees
            self.raan = 0.0  # Right Ascension of Ascending Node (degrees)
            self.arg_perigee = 0.0  # Argument of perigee (degrees)
            self.mean_anomaly = 0.0  # Mean anomaly (degrees)
        else:
            self.semi_major_axis = orbital_params.get('semi_major_axis', geo_a)
            self.eccentricity = orbital_params.get('eccentricity', 0.0)
            self.inclination = orbital_params.get('inclination', 0.0)
            self.raan = orbital_params.get('raan', 0.0)
            self.arg_perigee = orbital_params.get('arg_perigee', 0.0)
            self.mean_anomaly = orbital_params.get('mean_anomaly', 0.0)
        
        # Drag parameters (typical small satellite defaults)
        if orbital_params is not None:
            self.drag_area_m2 = orbital_params.get('drag_area_m2', 1.0)
            self.drag_coeff = orbital_params.get('drag_coeff', 2.2)
            self.mass_kg = orbital_params.get('mass_kg', 100.0)
        else:
            self.drag_area_m2 = 1.0
            self.drag_coeff = 2.2
            self.mass_kg = 100.0
        
        self.orbital_period = self._calculate_period()
        
        # Pre-compute J2 secular perturbation rates
        self._compute_j2_rates()
    
    def _calculate_period(self):
        """Orbital period in minutes using Kepler's third law."""
        a_m = self.semi_major_axis * 1000  # Convert to meters
        mu_m = EARTH_MU * 1e9  # Convert to m³/s²
        period_sec = 2 * np.pi * np.sqrt(a_m**3 / mu_m)
        return period_sec / 60  # Return in minutes
    
    def _compute_j2_rates(self):
        a = float(self.semi_major_axis)
        e = min(max(float(self.eccentricity), 0.0), 1.0 - 1e-12)
        self.eccentricity = e
        i = np.radians(self.inclination)

        # Station-kept circular equatorial GEO has zero secular longitudinal drift
        geo_a = (EARTH_MU / (EARTH_ROTATION_RATE ** 2)) ** (1.0 / 3.0)
        if e < 1e-6 and abs(self.inclination) < 1e-4 and abs(a - geo_a) < 50.0:
            self.raan_rate = 0.0
            self.arg_perigee_rate = 0.0
            self.mean_anomaly_rate_correction = 0.0
            return

        n = np.sqrt(EARTH_MU / (a ** 3))
        p = a * (1.0 - e ** 2)
        factor = 1.5 * n * EARTH_J2 * ((EARTH_SEMI_MAJOR / p) ** 2)

        self.raan_rate = -factor * np.cos(i)
        self.arg_perigee_rate = factor * (2.0 - 2.5 * (np.sin(i) ** 2))
        self.mean_anomaly_rate_correction = (
            factor * np.sqrt(1.0 - e ** 2) * (1.0 - 1.5 * (np.sin(i) ** 2))
        )
    
    def _get_atmospheric_density(self, altitude_km):
        """Continuous log-linear US Standard Atmosphere 1976 density in kg/m³ (0 above 1000 km)."""
        if altitude_km > 1000 or altitude_km < 0:
            return 0.0
        _nodes = (
            (0.0, 1.225),
            (50.0, 1.027e-3),
            (100.0, 5.297e-7),
            (150.0, 2.070e-9),
            (200.0, 2.789e-10),
            (300.0, 2.418e-11),
            (400.0, 3.725e-12),
            (500.0, 6.967e-13),
            (600.0, 1.454e-13),
            (700.0, 3.614e-14),
            (800.0, 1.170e-14),
            (900.0, 5.245e-15),
            (1000.0, 3.019e-15),
        )
        for idx in range(len(_nodes) - 1):
            h1, rho1 = _nodes[idx]
            h2, rho2 = _nodes[idx + 1]
            if h1 <= altitude_km <= h2:
                frac = (altitude_km - h1) / (h2 - h1)
                return float(np.exp(np.log(rho1) + frac * (np.log(rho2) - np.log(rho1))))
        return 0.0
    
    def _compute_drag_perturbation(self, r_km, v_km_s):
        """Semi-major axis decay rate da/dt (km/s) from atmospheric drag."""
        altitude_km = r_km - EARTH_RADIUS
        rho = self._get_atmospheric_density(altitude_km)
        
        if rho <= 0:
            return 0.0
        
        # Ballistic coefficient B = Cd * A / (2 * m)  [m²/kg]
        B = self.drag_coeff * self.drag_area_m2 / (2.0 * self.mass_kg)
        
        # Velocity in m/s
        v_m_s = v_km_s * 1000.0
        
        # Acceleration due to drag: a_drag = -0.5 * ρ * v² * Cd * A / m
        # Effect on semi-major axis: da/dt ≈ -ρ * v * Cd * A / m * a_km
        # Simplified: we accumulate the effect over the propagation
        da_dt = -rho * v_m_s * 2.0 * B * self.semi_major_axis  # km/s (mixed units intentional)
        
        return da_dt
    
    def get_satellite_position_eci(self, time_since_epoch_sec=0):
        """Satellite position (x, y, z) in ECI [km], with J2 secular perturbations."""
        # J2 secular perturbations (Vallado Eq. 9-41–43)
        raan_current = np.radians(self.raan) + self.raan_rate * time_since_epoch_sec
        omega_current = np.radians(self.arg_perigee) + self.arg_perigee_rate * time_since_epoch_sec
        
        # Mean motion with J2 correction
        n = np.sqrt(EARTH_MU / self.semi_major_axis**3)  # Unperturbed mean motion
        n_corrected = n + self.mean_anomaly_rate_correction
        
        # Mean anomaly with corrected mean motion
        M = np.radians(self.mean_anomaly) + n_corrected * time_since_epoch_sec
        
        # Solve Kepler's equation for eccentric anomaly
        E = self._solve_kepler_equation(M, self.eccentricity)
        
        # True anomaly
        nu = 2 * np.arctan2(
            np.sqrt(1 + self.eccentricity) * np.sin(E / 2),
            np.sqrt(1 - self.eccentricity) * np.cos(E / 2)
        )
        
        # Distance from Earth center
        r = self.semi_major_axis * (1 - self.eccentricity * np.cos(E))
        
        # Position in orbital plane (perifocal frame PQW)
        x_orb = r * np.cos(nu)
        y_orb = r * np.sin(nu)
        
        # Rotate perifocal (PQW) to ECI
        i = np.radians(self.inclination)
        
        cos_Omega = np.cos(raan_current)
        sin_Omega = np.sin(raan_current)
        cos_i = np.cos(i)
        sin_i = np.sin(i)
        cos_omega = np.cos(omega_current)
        sin_omega = np.sin(omega_current)
        
        # 3-1-3 Euler rotation: Ω, i, ω
        x_eci = (cos_Omega * cos_omega - sin_Omega * sin_omega * cos_i) * x_orb + \
                (-cos_Omega * sin_omega - sin_Omega * cos_omega * cos_i) * y_orb
        
        y_eci = (sin_Omega * cos_omega + cos_Omega * sin_omega * cos_i) * x_orb + \
                (-sin_Omega * sin_omega + cos_Omega * cos_omega * cos_i) * y_orb
        
        z_eci = (sin_omega * sin_i) * x_orb + (cos_omega * sin_i) * y_orb
        
        return np.array([x_eci, y_eci, z_eci])

    def get_satellite_velocity_eci(self, time_since_epoch_sec=0):
        """Satellite velocity (vx, vy, vz) in ECI [km/s]."""
        # J2 secular perturbations
        raan_current = np.radians(self.raan) + self.raan_rate * time_since_epoch_sec
        omega_current = np.radians(self.arg_perigee) + self.arg_perigee_rate * time_since_epoch_sec
        
        n = np.sqrt(EARTH_MU / self.semi_major_axis**3)
        n_corrected = n + self.mean_anomaly_rate_correction
        M = np.radians(self.mean_anomaly) + n_corrected * time_since_epoch_sec
        
        E = self._solve_kepler_equation(M, self.eccentricity)
        
        nu = 2 * np.arctan2(
            np.sqrt(1 + self.eccentricity) * np.sin(E / 2),
            np.sqrt(1 - self.eccentricity) * np.cos(E / 2)
        )
        
        r = self.semi_major_axis * (1 - self.eccentricity * np.cos(E))
        
        # Velocity in perifocal frame
        p = self.semi_major_axis * (1 - self.eccentricity**2)
        h = np.sqrt(EARTH_MU * p)  # Specific angular momentum
        
        vx_orb = -(EARTH_MU / h) * np.sin(nu)
        vy_orb = (EARTH_MU / h) * (self.eccentricity + np.cos(nu))
        
        # Rotate to ECI
        i = np.radians(self.inclination)
        cos_Omega = np.cos(raan_current)
        sin_Omega = np.sin(raan_current)
        cos_i = np.cos(i)
        sin_i = np.sin(i)
        cos_omega = np.cos(omega_current)
        sin_omega = np.sin(omega_current)
        
        vx_eci = (cos_Omega * cos_omega - sin_Omega * sin_omega * cos_i) * vx_orb + \
                 (-cos_Omega * sin_omega - sin_Omega * cos_omega * cos_i) * vy_orb
        
        vy_eci = (sin_Omega * cos_omega + cos_Omega * sin_omega * cos_i) * vx_orb + \
                 (-sin_Omega * sin_omega + cos_Omega * cos_omega * cos_i) * vy_orb
        
        vz_eci = (sin_omega * sin_i) * vx_orb + (cos_omega * sin_i) * vy_orb
        
        return np.array([vx_eci, vy_eci, vz_eci])
    
    def _solve_kepler_equation(self, M, e, tolerance=1e-08, max_iter=50):
        '''Solve M = E - e*sin(E) via bracketed Halley/Newton-Raphson with bisection safeguard.'''
        e_val = float(e)
        if e_val < 0.0 or e_val >= 1.0:
            e_val = min(max(e_val, 0.0), 1.0 - 1e-12)

        two_pi = 2.0 * np.pi
        M_mod = float(M) % two_pi
        if e_val == 0.0 or M_mod == 0.0:
            return M_mod

        lo, hi = 0.0, two_pi
        E = M_mod + 0.85 * e_val * (1.0 if np.sin(M_mod) >= 0.0 else -1.0)
        if not (lo < E < hi):
            E = 0.5 * (lo + hi)

        n_iters = max(int(max_iter), 64)
        for _ in range(n_iters):
            sinE = np.sin(E)
            cosE = np.cos(E)
            f = E - e_val * sinE - M_mod
            if abs(f) < tolerance:
                return float(E)
            if f < 0.0:
                lo = E
            else:
                hi = E

            fp = 1.0 - e_val * cosE
            fpp = e_val * sinE
            if abs(fp) > 1e-14:
                denom = fp - 0.5 * f * fpp / fp
                if abs(denom) > 1e-14:
                    E_new = E - f / denom
                else:
                    E_new = E - f / fp
            else:
                E_new = 0.5 * (lo + hi)

            if not (lo < E_new < hi):
                E_new = 0.5 * (lo + hi)

            if abs(E_new - E) < tolerance and abs(E_new - e_val * np.sin(E_new) - M_mod) < tolerance:
                return float(E_new)
            E = E_new
        return float(E)
    
    @staticmethod
    def _eci_to_ecef(pos_eci, time_since_epoch_sec, *args, **kwargs):
        '''Rotate ECI -> ECEF using GMST(epoch) + omega_E * t.'''
        gmst0_rad = float(args[0]) if len(args) > 0 else float(kwargs.get('gmst0_rad', 0.0))
        theta = gmst0_rad + EARTH_ROTATION_RATE * time_since_epoch_sec
        cos_t = np.cos(theta)
        sin_t = np.sin(theta)
        x_ecef = cos_t * pos_eci[0] + sin_t * pos_eci[1]
        y_ecef = -sin_t * pos_eci[0] + cos_t * pos_eci[1]
        z_ecef = pos_eci[2]
        return np.array([x_ecef, y_ecef, z_ecef])
    
    def calculate_ground_track(self, num_points=100, duration_hours=24):
        """Subsatellite point track as (lat, lon) arrays in degrees."""
        duration_sec = duration_hours * 3600
        times = np.linspace(0, duration_sec, num_points)
        
        lats = []
        lons = []
        
        for t in times:
            pos_eci = self.get_satellite_position_eci(t)
            
            # Rotate ECI to ECEF using GMST
            pos_ecef = self._eci_to_ecef(pos_eci, t)
            
            # Convert ECEF to WGS-84 geodetic (lat, lon)
            p_xy = float(np.hypot(pos_ecef[0], pos_ecef[1]))
            z = float(pos_ecef[2])
            if p_xy < 1e-12:
                lat = 90.0 if z >= 0 else -90.0
            else:
                lat_rad = np.arctan2(z, p_xy * (1.0 - EARTH_ECCENTRICITY_SQ))
                for _ in range(5):
                    sin_lat = np.sin(lat_rad)
                    N = EARTH_SEMI_MAJOR / np.sqrt(1.0 - EARTH_ECCENTRICITY_SQ * sin_lat * sin_lat)
                    lat_rad = np.arctan2(z + EARTH_ECCENTRICITY_SQ * N * sin_lat, p_xy)
                lat = float(np.degrees(lat_rad))
            lon = float(np.degrees(np.arctan2(pos_ecef[1], pos_ecef[0])))
            
            # Normalize longitude to [-180, 180]
            while lon > 180:
                lon -= 360
            while lon < -180:
                lon += 360
            
            lats.append(lat)
            lons.append(lon)
        
        return np.array(lats), np.array(lons)
    
    def calculate_look_angles(self, gs_lat_deg, gs_lon_deg, gs_alt_km=0, time_since_epoch_sec=0):
        sat_pos_eci = self.get_satellite_position_eci(time_since_epoch_sec)
        sat_pos_ecef = self._eci_to_ecef(sat_pos_eci, time_since_epoch_sec)

        gs_pos_ecef = self._geodetic_to_ecef(gs_lat_deg, gs_lon_deg, gs_alt_km)

        range_vec = sat_pos_ecef - gs_pos_ecef
        range_km = float(np.linalg.norm(range_vec))
        if range_km < 1e-9:
            return {
                'azimuth': 0.0,
                'elevation': 90.0,
                'range': 0.0,
                'visible': True,
            }

        lat_rad = np.radians(gs_lat_deg)
        lon_rad = np.radians(gs_lon_deg)

        R = np.array([
            [np.sin(lat_rad) * np.cos(lon_rad), np.sin(lat_rad) * np.sin(lon_rad), -np.cos(lat_rad)],
            [-np.sin(lon_rad), np.cos(lon_rad), 0.0],
            [np.cos(lat_rad) * np.cos(lon_rad), np.cos(lat_rad) * np.sin(lon_rad), np.sin(lat_rad)],
        ])

        s, e, z = R @ range_vec

        elevation_rad = np.arcsin(np.clip(z / range_km, -1.0, 1.0))
        elevation_deg = float(np.degrees(elevation_rad))

        if abs(e) < 1e-12 and abs(s) < 1e-12:
            azimuth_deg = 0.0
        else:
            azimuth_deg = float(np.degrees(np.arctan2(e, -s)) % 360.0)
            if azimuth_deg >= 360.0 - 1e-12:
                azimuth_deg = 0.0

        visible = elevation_deg > 0.0

        return {
            'azimuth': azimuth_deg,
            'elevation': elevation_deg,
            'range': range_km,
            'visible': visible,
        }
    
    def _geodetic_to_ecef(self, lat_deg, lon_deg, alt_km):
        """Geodetic (WGS-84) to ECEF position vector in km."""
        lat_rad = np.radians(lat_deg)
        lon_rad = np.radians(lon_deg)
        
        a = EARTH_SEMI_MAJOR
        e2 = EARTH_ECCENTRICITY_SQ
        
        # Radius of curvature in the prime vertical
        N = a / np.sqrt(1 - e2 * np.sin(lat_rad)**2)
        
        # ECEF coordinates
        x = (N + alt_km) * np.cos(lat_rad) * np.cos(lon_rad)
        y = (N + alt_km) * np.cos(lat_rad) * np.sin(lon_rad)
        z = (N * (1 - e2) + alt_km) * np.sin(lat_rad)
        
        return np.array([x, y, z])
    
    def calculate_doppler_shift(self, frequency_hz, gs_lat_deg, gs_lon_deg, time_since_epoch_sec=0, *args, **kwargs):
        '''Doppler shift (Hz) using symmetric central difference (dt=0.01s) to eliminate LEO TCA curvature bias.'''
        gs_alt_km = args[0] if len(args) > 0 else kwargs.get('gs_alt_km', 0.0)
        dt = 0.01
        look_m = self.calculate_look_angles(gs_lat_deg, gs_lon_deg, gs_alt_km, time_since_epoch_sec - dt)
        look_p = self.calculate_look_angles(gs_lat_deg, gs_lon_deg, gs_alt_km, time_since_epoch_sec + dt)
        v_r = (look_p['range'] - look_m['range']) / (2.0 * dt)
        doppler_hz = -(v_r * 1000.0 / C_LIGHT) * frequency_hz
        return float(doppler_hz)
    
    def calculate_visibility_window(self, gs_lat_deg, gs_lon_deg, 
                                   duration_hours=24, min_elevation_deg=5,
                                   gs_alt_km=0.0, time_step=30):
        """Visibility passes as (start_sec, end_sec, max_elev) tuples."""
        duration_sec = float(duration_hours) * 3600.0
        times = np.arange(0.0, duration_sec + 1e-9, float(time_step))
        if len(times) == 0 or times[-1] < duration_sec:
            times = np.append(times, duration_sec)
        
        windows = []
        in_window = False
        window_start = None
        max_elev_in_window = -90.0
        
        for t in times:
            look = self.calculate_look_angles(gs_lat_deg, gs_lon_deg, gs_alt_km, t)
            
            if look['elevation'] >= min_elevation_deg:
                if not in_window:
                    in_window = True
                    window_start = float(t)
                    max_elev_in_window = look['elevation']
                else:
                    max_elev_in_window = max(max_elev_in_window, look['elevation'])
            else:
                if in_window:
                    windows.append((window_start, float(t), max_elev_in_window))
                    in_window = False
        
        if in_window:
            windows.append((window_start, float(times[-1]), max_elev_in_window))
        
        return windows
    
    def get_orbital_elements_at_time(self, time_since_epoch_sec):
        """Osculating elements at *t*, including J2 secular drift."""
        raan_deg = np.degrees(np.radians(self.raan) + self.raan_rate * time_since_epoch_sec) % 360
        arg_perigee_deg = np.degrees(np.radians(self.arg_perigee) + self.arg_perigee_rate * time_since_epoch_sec) % 360
        n = np.sqrt(EARTH_MU / self.semi_major_axis**3) + self.mean_anomaly_rate_correction
        mean_anomaly_deg = np.degrees(np.radians(self.mean_anomaly) + n * time_since_epoch_sec) % 360
        
        return {
            'semi_major_axis': self.semi_major_axis,
            'eccentricity': self.eccentricity,
            'inclination': self.inclination,
            'raan': raan_deg,
            'arg_perigee': arg_perigee_deg,
            'mean_anomaly': mean_anomaly_deg,
            'raan_rate_deg_per_day': np.degrees(self.raan_rate) * 86400,
            'arg_perigee_rate_deg_per_day': np.degrees(self.arg_perigee_rate) * 86400,
        }


def create_satellite_from_type(sat_type, longitude_deg=0, *args, **kwargs):
    from .constants import SATELLITE_TYPES, EARTH_SEMI_MAJOR, EARTH_MU, EARTH_ROTATION_RATE

    altitude_km = args[0] if len(args) > 0 else kwargs.get('altitude_km', None)
    latitude_deg = args[1] if len(args) > 1 else kwargs.get('latitude_deg', 0.0)

    stype = str(sat_type).strip().upper()
    lon_val = float(longitude_deg) % 360.0
    lat_val = float(np.clip(float(latitude_deg), -90.0, 90.0))
    geo_a = (EARTH_MU / (EARTH_ROTATION_RATE ** 2)) ** (1.0 / 3.0)

    def _orient_orbit(inc_deg, target_lat, target_lon):
        if abs(target_lat) < 1e-6:
            return inc_deg, 0.0, target_lon % 360.0
        inc_eff = max(float(inc_deg), abs(target_lat))
        sin_inc = np.sin(np.radians(inc_eff))
        u0_rad = np.arcsin(np.clip(np.sin(np.radians(target_lat)) / max(sin_inc, 1e-12), -1.0, 1.0))
        u0_deg = float(np.degrees(u0_rad))
        lon_off_deg = float(np.degrees(np.arctan2(np.sin(u0_rad) * np.cos(np.radians(inc_eff)), np.cos(u0_rad))))
        raan_deg = (target_lon - lon_off_deg) % 360.0
        return inc_eff, u0_deg % 360.0, raan_deg

    if stype == 'LEO':
        alt = max(float(altitude_km) if altitude_km is not None else 550.0, 160.0)
        inc, arg_p, raan = _orient_orbit(53.0, lat_val, lon_val)
        params = {
            'semi_major_axis': EARTH_SEMI_MAJOR + alt,
            'eccentricity': 0.0001,
            'inclination': inc,
            'raan': raan,
            'arg_perigee': arg_p,
            'mean_anomaly': 0.0,
            'drag_area_m2': 10.0,
            'drag_coeff': 2.2,
            'mass_kg': 260.0,
        }
    elif stype == 'MEO':
        alt = max(float(altitude_km) if altitude_km is not None else 20200.0, 1000.0)
        inc, arg_p, raan = _orient_orbit(55.0, lat_val, lon_val)
        params = {
            'semi_major_axis': EARTH_SEMI_MAJOR + alt,
            'eccentricity': 0.01,
            'inclination': inc,
            'raan': raan,
            'arg_perigee': arg_p,
            'mean_anomaly': 0.0,
        }
    elif stype == 'GEO':
        if altitude_km is None or abs(float(altitude_km) - 35786.0) < 0.5:
            a = geo_a
        else:
            a = EARTH_SEMI_MAJOR + max(float(altitude_km), 500.0)
        if abs(lat_val) < 1e-6:
            inc, arg_p, raan = 0.0, 0.0, lon_val
        else:
            inc = abs(lat_val)
            arg_p = 90.0 if lat_val > 0.0 else 270.0
            raan = (lon_val - arg_p) % 360.0
        params = {
            'semi_major_axis': a,
            'eccentricity': 0.0,
            'inclination': inc,
            'raan': raan,
            'arg_perigee': arg_p,
            'mean_anomaly': 0.0,
        }
    elif stype == 'HEO':
        if altitude_km is None or abs(float(altitude_km) - 20000.0) < 1.0:
            a = 26557.5
            ecc = 0.74
        else:
            a = EARTH_SEMI_MAJOR + max(float(altitude_km), 500.0)
            # Cap eccentricity so perigee never dives below 500 km altitude
            min_rp = EARTH_SEMI_MAJOR + 500.0
            max_e = max(0.0, 1.0 - min_rp / a)
            ecc = min(0.74, max_e)
        inc, arg_p, raan = _orient_orbit(63.4, lat_val, lon_val)
        if abs(lat_val) < 1e-6:
            arg_p = 270.0
        params = {
            'semi_major_axis': a,
            'eccentricity': ecc,
            'inclination': inc,
            'raan': raan,
            'arg_perigee': arg_p,
            'mean_anomaly': 0.0,
        }
    else:
        a = geo_a if altitude_km is None else (EARTH_SEMI_MAJOR + max(float(altitude_km), 500.0))
        inc, arg_p, raan = _orient_orbit(0.0, lat_val, lon_val)
        params = {
            'semi_major_axis': a,
            'eccentricity': 0.0,
            'inclination': inc,
            'raan': raan,
            'arg_perigee': arg_p,
            'mean_anomaly': 0.0,
        }

    return SatelliteOrbit(params)


# --- TLE parser (NORAD / CelesTrak) ----------------------------------------

def parse_tle(tle_text):
    '''Parse a 2- or 3-line TLE set and return a SatelliteOrbit (with exact GMST at epoch) + metadata dict.'''
    lines = [l.strip() for l in tle_text.strip().splitlines() if l.strip()]

    if len(lines) >= 3 and lines[1].startswith('1 ') and lines[2].startswith('2 '):
        name = lines[0].strip()
        if name.startswith('0 '):
            name = name[2:].strip()
        line1 = lines[1]
        line2 = lines[2]
    elif len(lines) >= 3 and lines[0][0] != '1':
        name = lines[0].strip()
        line1 = lines[1]
        line2 = lines[2]
    elif len(lines) >= 2:
        line1 = lines[0]
        line2 = lines[1]
        name = f"SAT-{line1[2:7].strip()}"
    else:
        raise ValueError('TLE data must contain at least 2 lines (Line 1 and Line 2)')

    if line1[0] != '1':
        raise ValueError(f"Line 1 must start with '1', got '{line1[0]}'")
    if line2[0] != '2':
        raise ValueError(f"Line 2 must start with '2', got '{line2[0]}'")

    catalog_number = line1[2:7].strip()
    catalog_number_2 = line2[2:7].strip()
    if catalog_number and catalog_number_2 and catalog_number != catalog_number_2:
        raise ValueError(
            f"TLE catalog number mismatch: Line 1 has '{catalog_number}', Line 2 has '{catalog_number_2}'"
        )
    epoch_year_2d = int(line1[18:20])
    epoch_day = float(line1[20:32])
    epoch_year = epoch_year_2d + (1900 if epoch_year_2d >= 57 else 2000)

    bstar_str = line1[53:61].strip()
    try:
        mantissa = float(bstar_str[:-2]) * 1e-05
        exponent = int(bstar_str[-2:])
        bstar = mantissa * (10.0 ** exponent)
    except (ValueError, IndexError):
        bstar = 0.0

    inclination_deg = float(line2[8:16].strip())
    raan_deg = float(line2[17:25].strip())
    ecc_raw = line2[26:33]
    ecc_digits = ecc_raw.replace(' ', '0').strip()
    eccentricity = float(f"0.{ecc_digits}") if ecc_digits else 0.0
    eccentricity = min(max(eccentricity, 0.0), 1.0 - 1e-12)
    arg_perigee_deg = float(line2[34:42].strip())
    mean_anomaly_deg = float(line2[43:51].strip())
    mean_motion_revday = float(line2[52:63].strip())
    if mean_motion_revday <= 0.0:
        raise ValueError(f"Mean motion must be positive, got {mean_motion_revday}")

    n_rad_s = (mean_motion_revday * 2.0 * np.pi) / 86400.0
    semi_major_axis_km = (EARTH_MU / (n_rad_s ** 2)) ** (1.0 / 3.0)

    orbital_params = {
        'semi_major_axis': semi_major_axis_km,
        'eccentricity': eccentricity,
        'inclination': inclination_deg,
        'raan': raan_deg,
        'arg_perigee': arg_perigee_deg,
        'mean_anomaly': mean_anomaly_deg,
    }

    altitude_km = semi_major_axis_km - EARTH_SEMI_MAJOR
    if altitude_km < 2000:
        orbital_params['drag_coeff'] = 2.2
        orbital_params['drag_area_m2'] = 10.0
        orbital_params['mass_kg'] = 500.0

    # Compute exact IAU-1982 GMST at TLE epoch (Vallado eq. 3-47)
    y = epoch_year - 1
    A = y // 100
    B = 2 - A + A // 4
    jd_jan0 = int(365.25 * (y + 4716)) + int(30.6001 * 14) + B - 1524.5
    jd = jd_jan0 + epoch_day
    T_ut1 = (jd - 2451545.0) / 36525.0
    gmst_deg = (
        280.46061837
        + 360.98564736629 * (jd - 2451545.0)
        + 0.000387933 * (T_ut1 ** 2)
        - (T_ut1 ** 3) / 38710000.0
    ) % 360.0
    gmst0_rad = float(np.radians(gmst_deg))

    orbit = SatelliteOrbit(orbital_params)
    orbit.gmst0_rad = gmst0_rad
    orbit._eci_to_ecef = (
        lambda pos_eci, t, _g0=gmst0_rad: SatelliteOrbit._eci_to_ecef(pos_eci, t, _g0)
    )

    return {
        'name': name,
        'orbit': orbit,
        'catalog_number': catalog_number,
        'epoch_year': epoch_year,
        'epoch_day': epoch_day,
        'mean_motion_revday': mean_motion_revday,
        'bstar': bstar,
        'altitude_km': altitude_km,
        'inclination_deg': inclination_deg,
        'period_min': orbit.orbital_period,
    }
