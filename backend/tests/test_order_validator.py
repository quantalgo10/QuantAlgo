"""
Test OrderValidator Integration
Tests pre-trade validation to ensure broker rejections are prevented
"""
import pytest
from unittest.mock import Mock, MagicMock
from src.validators.order_validator import OrderValidator


class TestOrderValidator:
    """Test suite for OrderValidator"""
    
    def setup_method(self):
        """Setup mock broker API for each test"""
        self.mock_broker_api = Mock()
        self.validator = OrderValidator(self.mock_broker_api)
    
    def test_valid_order_passes(self):
        """Test that a valid order passes all validation checks"""
        # Mock successful symbol search
        self.mock_broker_api.searchScrip.return_value = {
            'status': True,
            'data': [{
                'symbol': 'CRUDEOIL26JANFUT',
                'name': 'CRUDEOIL JAN FUT',
                'exch_seg': 'MCX',
                'token': '236017'
            }]
        }
        
        # Mock sufficient funds (₹200,000 available)
        self.mock_broker_api.rmsLimit.return_value = {
            'status': True,
            'data': {
                'availablecash': 200000.00,
                'collateral': 0
            }
        }
        
        # Mock lot size info (optional)
        self.mock_broker_api.getMarketData.return_value = {
            'status': True,
            'data': [{
                'lotsize': 100
            }]
        }
        
        is_valid, error_msg = self.validator.validate_order(
            symbol='CRUDEOIL26JANFUT',
            quantity=100,  # 1 lot
            price=5500.0,
            order_type='BUY'
        )
        
        assert is_valid is True, f"Expected valid order but got: {error_msg}"
        assert error_msg == ""
        print("✅ Valid order test PASSED")
    
    def test_insufficient_margin_fails(self):
        """Test that order fails when insufficient margin available"""
        # Mock successful symbol search
        self.mock_broker_api.searchScrip.return_value = {
            'status': True,
            'data': [{'symbol': 'CRUDEOIL26JANFUT', 'exch_seg': 'MCX', 'token': '236017'}]
        }
        
        # Mock insufficient funds (only ₹1000 available)
        self.mock_broker_api.rmsLimit.return_value = {
            'status': True,
            'data': {
                'availablecash': 1000.00,
                'collateral': 0
            }
        }
        
        is_valid, error_msg = self.validator.validate_order(
            symbol='CRUDEOIL26JANFUT',
            quantity=100,
            price=5500.0,
            order_type='BUY'
        )
        
        assert is_valid is False
        assert "Insufficient margin" in error_msg
        print(f"✅ Insufficient margin test PASSED: {error_msg}")
    
    def test_invalid_symbol_fails(self):
        """Test that order fails for invalid/non-existent symbol"""
        # Mock failed symbol search (no data)
        self.mock_broker_api.searchScrip.return_value = {
            'status': False,
            'message': 'No results found',
            'data': None
        }
        
        # Mock sufficient funds (so it fails on symbol only)
        self.mock_broker_api.rmsLimit.return_value = {
            'status': True,
            'data': {
                'availablecash': 200000.00
            }
        }
        
        is_valid, error_msg = self.validator.validate_order(
            symbol='INVALIDSYMBOL',
            quantity=100,
            price=5500.0,
            order_type='BUY'
        )
        
        assert is_valid is False, "Expected invalid order for bad symbol"
        assert "Symbol not found" in error_msg or "INVALIDSYMBOL" in error_msg
        print(f"✅ Invalid symbol test PASSED: {error_msg}")
    
    def test_zero_quantity_fails(self):
        """Test that order fails for zero or negative quantity"""
        # Mock successful symbol search
        self.mock_broker_api.searchScrip.return_value = {
            'status': True,
            'data': [{'symbol': 'CRUDEOIL26JANFUT', 'exch_seg': 'MCX', 'token': '236017'}]
        }
        
        is_valid, error_msg = self.validator.validate_order(
            symbol='CRUDEOIL26JANFUT',
            quantity=0,
            price=5500.0,
            order_type='BUY'
        )
        
        assert is_valid is False
        assert "Quantity must be greater than 0" in error_msg
        print(f"✅ Zero quantity test PASSED: {error_msg}")
    
    def test_invalid_price_fails(self):
        """Test that order fails for invalid price"""
        # Mock successful symbol search
        self.mock_broker_api.searchScrip.return_value = {
            'status': True,
            'data': [{'symbol': 'CRUDEOIL26JANFUT', 'exch_seg': 'MCX', 'token': '236017'}]
        }
        
        is_valid, error_msg = self.validator.validate_order(
            symbol='CRUDEOIL26JANFUT',
            quantity=100,
            price=0,  # Invalid price
            order_type='BUY'
        )
        
        assert is_valid is False
        assert "Price must be greater than 0" in error_msg
        print(f"✅ Invalid price test PASSED: {error_msg}")
    
    def test_broker_api_failure_handled(self):
        """Test that validator handles broker API failures gracefully"""
        # Mock broker API exception on symbol search
        self.mock_broker_api.searchScrip.side_effect = Exception("API connection failed")
        
        # Mock sufficient funds (if it gets that far)
        self.mock_broker_api.rmsLimit.return_value = {
            'status': True,
            'data': {'availablecash': 200000.00}
        }
        
        is_valid, error_msg = self.validator.validate_order(
            symbol='CRUDEOIL26JANFUT',
            quantity=100,
            price=5500.0,
            order_type='BUY'
        )
        
        # Should fail due to symbol validation error
        assert is_valid is False, "Expected order to fail when API throws exception"
        assert "Symbol not found" in error_msg or "CRUDEOIL26JANFUT" in error_msg
        print(f"✅ API failure handling test PASSED: {error_msg}")


def run_manual_tests():
    """Run tests manually without pytest"""
    print("\n" + "="*60)
    print("🧪 TESTING ORDER VALIDATOR")
    print("="*60 + "\n")
    
    test = TestOrderValidator()
    
    tests = [
        ("Valid Order", test.test_valid_order_passes),
        ("Insufficient Margin", test.test_insufficient_margin_fails),
        ("Invalid Symbol", test.test_invalid_symbol_fails),
        ("Zero Quantity", test.test_zero_quantity_fails),
        ("Invalid Price", test.test_invalid_price_fails),
        ("Broker API Failure", test.test_broker_api_failure_handled),
    ]
    
    passed = 0
    failed = 0
    
    for name, test_func in tests:
        try:
            test.setup_method()
            print(f"\n🔬 Testing: {name}")
            test_func()
            passed += 1
        except AssertionError as e:
            print(f"❌ FAILED: {name} - {e}")
            failed += 1
        except Exception as e:
            print(f"❌ ERROR: {name} - {e}")
            failed += 1
    
    print("\n" + "="*60)
    print(f"📊 RESULTS: {passed} passed, {failed} failed")
    print("="*60 + "\n")
    
    return failed == 0


if __name__ == '__main__':
    success = run_manual_tests()
    exit(0 if success else 1)
