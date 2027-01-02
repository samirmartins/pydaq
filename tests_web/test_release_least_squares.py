"""Independent binary64 QR snapshots from the published v0.0.9 Linux runtime."""
import numpy as np
import pytest


def test_release_reduction_reproduces_householder_factor_and_target_without_touching_inputs():
    from virtual_lab.sim_web.release_qr import reduce_qr

    rng=np.random.default_rng(147)
    matrix=rng.integers(-8,9,(35,5)).astype(float)/7
    target=rng.integers(-12,13,35).astype(float)/11
    old_a,old_b=matrix.copy(),target.copy()
    r,c=reduce_qr(matrix,target)
    packed=["0x1.266c3701102dfp+2 0x1.4712c0ee2c24ap-2 0x1.27464381aef61p+0 -0x1.b419013d902f0p-5 0x1.b1d38a913e1acp-1",
            "-0x1.e2691dafe5e72p+1 -0x1.94a2ea03e9592p-1 -0x1.016094e40c628p-1 -0x1.482cf0189c2b0p+0",
            "0x1.d4c60b425af4ep+1 -0x1.9c2814431286ep-1 -0x1.9031ead3a1e40p+0",
            "0x1.215f39b77ddcbp+2 0x1.bb93dcbe0a490p-2","-0x1.c362a2fce1d8fp+1"]
    for j,row in enumerate(packed):
        np.testing.assert_array_equal(r[j,j:],[float.fromhex(v) for v in row.split()])
    projected="0x1.186852027e68ep-2 -0x1.fdfd630785716p-3 -0x1.2e410168d5fbep-1 -0x1.eb8209a6aac7ep-2 0x1.54d00208adc15p+0"
    np.testing.assert_array_equal(c.ravel(),[float.fromhex(v) for v in projected.split()])
    np.testing.assert_array_equal(matrix,old_a)
    np.testing.assert_array_equal(target,old_b)


@pytest.mark.parametrize("shape",[(24,3),(32,4),(65,5),(91,7)])
def test_fit_retains_the_minimum_norm_solution_for_dependent_columns(shape):
    from virtual_lab.sim_web.release_qr import release_lstsq

    rng=np.random.default_rng(7);a=rng.normal(size=shape);a[:,-1]=2*a[:,0];y=rng.normal(size=(len(a),1))
    np.testing.assert_allclose(release_lstsq(a,y),np.linalg.lstsq(a,y,rcond=None)[0],rtol=1e-12,atol=1e-12)


def test_reduced_system_matches_the_native_bidiagonal_and_projected_target():
    from virtual_lab.sim_web.release_qr import bidiagonalize, reduce_qr

    rng=np.random.default_rng(147)
    a=rng.integers(-8,9,(35,5)).astype(float)/7
    b=rng.integers(-12,13,35).astype(float)/11
    matrix, target, _ = bidiagonalize(*reduce_qr(a,b))
    reference = ['0x1.266c3701102dfp+2 -0x1.caf2fee61acb8p+1 0x1.9207a85323a22p+1 0x1.36f3da9472c04p+2 -0x1.016aaef87ff9cp+2', '-0x1.77a5716a4b464p+0 0x1.887e5d4d334edp+0 -0x1.32902723049cap+0 0x1.41022a5bc1de0p-4', '0x1.186852027e68ep-2 -0x1.e51d74ecdfb70p-1 0x1.ed5206b785b9cp-1 0x1.8805d3bd2b2c3p-1 0x1.eceb8000566c0p-6']
    for actual, expected in zip([np.diag(matrix),np.diag(matrix,1),target.ravel()],reference,strict=True):
        np.testing.assert_array_equal(actual,[float.fromhex(v) for v in expected.split()])


@pytest.mark.parametrize("scale",[1e-310,1e-280,1e280])
def test_extreme_scales_delegate_to_the_scaled_lapack_solver(scale):
    from virtual_lab.sim_web.release_qr import release_lstsq
    a=np.array([[1,0],[0,2],[3,1],[-1,1],[1,4],[0,0]],float)*scale
    y=np.array([1,1,2,-1,3,0.])*scale
    np.testing.assert_allclose(release_lstsq(a,y),np.linalg.lstsq(a,y,rcond=None)[0],rtol=1e-13)


@pytest.mark.parametrize("shape",[(1,3),(64,32),(2067,5),(9,3)])
def test_multitarget_and_zero_columns_match_the_minimum_norm_problem(shape):
    from virtual_lab.sim_web.release_qr import release_lstsq
    rng=np.random.default_rng(749);a=rng.normal(size=shape);a[:,-1]=0.;y=rng.normal(size=(len(a),2))
    np.testing.assert_allclose(release_lstsq(a,y),np.linalg.lstsq(a,y,rcond=None)[0],atol=5e-14)
