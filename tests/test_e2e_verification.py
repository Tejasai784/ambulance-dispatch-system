"""
End-to-end integration verification script:
Verifies all endpoints, static file serving, presets, search, replanning, and comparison.
"""

from fastapi.testclient import TestClient
from app import app

client = TestClient(app)


def test_e2e_health_and_static_files():
    # 1. Health check
    res = client.get('/api/health')
    assert res.status_code == 200
    assert res.json()['status'] == 'healthy'

    # 2. Static root index.html
    res = client.get('/')
    assert res.status_code == 200
    assert 'Dynamic Path Planner' in res.text

    # 3. Static CSS
    res = client.get('/static/styles.css')
    assert res.status_code == 200
    assert 'mode-warehouse' in res.text

    # 4. Static JS
    res = client.get('/static/script.js')
    assert res.status_code == 200
    assert 'triggerDynamicObstacle' in res.text


def test_e2e_presets_lifecycle():
    res = client.get('/api/presets')
    assert res.status_code == 200
    presets = res.json()
    assert len(presets) >= 4

    for p in presets:
        preset_id = p['id']
        pres_res = client.get(f'/api/presets/{preset_id}')
        assert pres_res.status_code == 200
        data = pres_res.json()
        assert len(data['grid']) == 25
        assert len(data['grid'][0]) == 25


def test_e2e_solve_with_waypoint():
    grid = [[1.0] * 25 for _ in range(25)]
    solve_res = client.post('/api/solve', json={
        'grid': grid,
        'start': {'r': 2, 'c': 2},
        'goal': {'r': 22, 'c': 22},
        'waypoint': {'r': 12, 'c': 12},
        'algorithm': 'astar',
        'movement': '4-dir',
        'mode': 'ambulance'
    })
    assert solve_res.status_code == 200
    s_data = solve_res.json()
    assert s_data['success'] is True
    assert len(s_data['path']) > 0
    assert s_data['total_cost'] > 0


def test_e2e_compare_all():
    grid = [[1.0] * 25 for _ in range(25)]
    comp_res = client.post('/api/compare', json={
        'grid': grid,
        'start': {'r': 2, 'c': 2},
        'goal': {'r': 22, 'c': 22},
        'waypoint': {'r': 12, 'c': 12},
        'movement': '4-dir',
        'mode': 'ambulance'
    })
    assert comp_res.status_code == 200
    c_data = comp_res.json()
    assert c_data['success'] is True
    assert 'astar' in c_data['results']
    assert 'dijkstra' in c_data['results']
    assert 'greedy' in c_data['results']
    assert 'bfs' in c_data['results']


def test_e2e_dynamic_replan():
    grid = [[1.0] * 25 for _ in range(25)]
    replan_res = client.post('/api/replan', json={
        'grid': grid,
        'current_position': {'r': 5, 'c': 5},
        'goal': {'r': 22, 'c': 22},
        'waypoint': {'r': 12, 'c': 12},
        'waypoint_reached': False,
        'algorithm': 'astar',
        'movement': '4-dir',
        'mode': 'ambulance',
        'obstacle_added': {'r': 6, 'c': 5}
    })
    assert replan_res.status_code == 200
    rp_data = replan_res.json()
    assert rp_data['success'] is True
    assert len(rp_data['path']) > 0
