import { useCallback, useEffect, useState } from 'react'
import { 
  Plus, Save, Trash2, ToggleLeft, ToggleRight, 
  RefreshCw, ChevronDown, ChevronRight, Settings2,
  AlertCircle, Check
} from 'lucide-react'
import { buildApiUrl } from '../utils/env'

const InstrumentConfig = () => {
  const [exchanges, setExchanges] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [success, setSuccess] = useState(null)
  const [expandedExchanges, setExpandedExchanges] = useState({})
  const [editingInstrument, setEditingInstrument] = useState(null)
  const [showAddForm, setShowAddForm] = useState(null) // exchange code or null

  // New instrument form state
  const [newInstrument, setNewInstrument] = useState({
    id: '',
    name: '',
    lot_size: 1,
    tick_size: 0.05,
    atm_interval: 50,
    enabled: false
  })

  const fetchExchanges = useCallback(async () => {
    setLoading(true)
    try {
      const response = await fetch(buildApiUrl('/api/admin/config/exchanges'))
      if (!response.ok) throw new Error('Failed to fetch exchanges')
      const data = await response.json()
      setExchanges(data.exchanges || [])
      
      // Expand all exchanges by default
      const expanded = {}
      data.exchanges?.forEach(ex => { expanded[ex.code] = true })
      setExpandedExchanges(expanded)
      
      setError(null)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    fetchExchanges()
  }, [fetchExchanges])

  const showSuccessMessage = (msg) => {
    setSuccess(msg)
    setTimeout(() => setSuccess(null), 3000)
  }

  const toggleExchange = (code) => {
    setExpandedExchanges(prev => ({ ...prev, [code]: !prev[code] }))
  }

  const handleToggleInstrument = async (exchange, instrumentId) => {
    try {
      const response = await fetch(
        buildApiUrl(`/api/admin/config/instrument/${exchange}/${instrumentId}/toggle`),
        { method: 'POST', credentials: 'include' }
      )
      
      if (response.status === 401) {
        setError('Admin authentication required. Please login to admin panel first.')
        return
      }
      
      if (!response.ok) throw new Error('Failed to toggle instrument')
      
      const data = await response.json()
      showSuccessMessage(data.message)
      fetchExchanges()
    } catch (err) {
      setError(err.message)
    }
  }

  const handleUpdateInstrument = async (exchange, instrumentId, updates) => {
    try {
      const response = await fetch(
        buildApiUrl(`/api/admin/config/instrument/${exchange}/${instrumentId}`),
        {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          credentials: 'include',
          body: JSON.stringify(updates)
        }
      )
      
      if (response.status === 401) {
        setError('Admin authentication required')
        return
      }
      
      if (!response.ok) throw new Error('Failed to update instrument')
      
      const data = await response.json()
      showSuccessMessage(data.message)
      setEditingInstrument(null)
      fetchExchanges()
    } catch (err) {
      setError(err.message)
    }
  }

  const handleAddInstrument = async (exchange) => {
    if (!newInstrument.id.trim()) {
      setError('Instrument ID is required')
      return
    }
    
    try {
      const response = await fetch(
        buildApiUrl(`/api/admin/config/instrument/${exchange}`),
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          credentials: 'include',
          body: JSON.stringify(newInstrument)
        }
      )
      
      if (response.status === 401) {
        setError('Admin authentication required')
        return
      }
      
      if (response.status === 409) {
        setError('Instrument already exists')
        return
      }
      
      if (!response.ok) throw new Error('Failed to add instrument')
      
      const data = await response.json()
      showSuccessMessage(data.message)
      setShowAddForm(null)
      setNewInstrument({ id: '', name: '', lot_size: 1, tick_size: 0.05, atm_interval: 50, enabled: false })
      fetchExchanges()
    } catch (err) {
      setError(err.message)
    }
  }

  const handleDeleteInstrument = async (exchange, instrumentId) => {
    if (!confirm(`Delete ${instrumentId} from ${exchange}?`)) return
    
    try {
      const response = await fetch(
        buildApiUrl(`/api/admin/config/instrument/${exchange}/${instrumentId}`),
        { method: 'DELETE', credentials: 'include' }
      )
      
      if (response.status === 401) {
        setError('Admin authentication required')
        return
      }
      
      if (!response.ok) throw new Error('Failed to delete instrument')
      
      const data = await response.json()
      showSuccessMessage(data.message)
      fetchExchanges()
    } catch (err) {
      setError(err.message)
    }
  }

  if (loading) {
    return (
      <div className="p-6">
        <div className="flex items-center gap-2 text-dark-muted">
          <RefreshCw className="animate-spin" size={20} />
          <span>Loading configuration...</span>
        </div>
      </div>
    )
  }

  return (
    <div className="p-6 max-w-6xl mx-auto">
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="text-2xl font-bold flex items-center gap-2">
            <Settings2 size={28} />
            Instrument Configuration
          </h1>
          <p className="text-dark-muted mt-1">
            Manage exchanges, instruments, lot sizes, and trading parameters
          </p>
        </div>
        <button
          onClick={fetchExchanges}
          className="btn btn-secondary flex items-center gap-2"
        >
          <RefreshCw size={16} />
          Refresh
        </button>
      </div>

      {/* Success/Error Messages */}
      {success && (
        <div className="mb-4 p-3 bg-profit/20 border border-profit/30 rounded-lg flex items-center gap-2 text-profit">
          <Check size={18} />
          {success}
        </div>
      )}
      {error && (
        <div className="mb-4 p-3 bg-loss/20 border border-loss/30 rounded-lg flex items-center gap-2 text-loss">
          <AlertCircle size={18} />
          {error}
          <button onClick={() => setError(null)} className="ml-auto text-sm underline">Dismiss</button>
        </div>
      )}

      {/* Exchanges List */}
      <div className="space-y-4">
        {exchanges.map(exchange => (
          <div key={exchange.code} className="card">
            {/* Exchange Header */}
            <div 
              className="p-4 flex items-center justify-between cursor-pointer hover:bg-dark-hover"
              onClick={() => toggleExchange(exchange.code)}
            >
              <div className="flex items-center gap-3">
                {expandedExchanges[exchange.code] ? 
                  <ChevronDown size={20} /> : 
                  <ChevronRight size={20} />
                }
                <div>
                  <h2 className="font-semibold text-lg">{exchange.name}</h2>
                  <span className="text-sm text-dark-muted">{exchange.code} • {exchange.instruments.length} instruments</span>
                </div>
              </div>
              <button
                onClick={(e) => { e.stopPropagation(); setShowAddForm(exchange.code) }}
                className="btn btn-primary btn-sm flex items-center gap-1"
              >
                <Plus size={14} />
                Add Instrument
              </button>
            </div>

            {/* Instruments Table */}
            {expandedExchanges[exchange.code] && (
              <div className="border-t border-dark-border">
                {/* Add Instrument Form */}
                {showAddForm === exchange.code && (
                  <div className="p-4 bg-dark-hover border-b border-dark-border">
                    <h3 className="font-medium mb-3">Add New Instrument to {exchange.code}</h3>
                    <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                      <input
                        type="text"
                        placeholder="ID (e.g., MIDCPNIFTY)"
                        value={newInstrument.id}
                        onChange={(e) => setNewInstrument(prev => ({ ...prev, id: e.target.value.toUpperCase() }))}
                        className="input"
                      />
                      <input
                        type="text"
                        placeholder="Display Name"
                        value={newInstrument.name}
                        onChange={(e) => setNewInstrument(prev => ({ ...prev, name: e.target.value }))}
                        className="input"
                      />
                      <input
                        type="number"
                        placeholder="Lot Size"
                        value={newInstrument.lot_size}
                        onChange={(e) => setNewInstrument(prev => ({ ...prev, lot_size: parseInt(e.target.value) || 1 }))}
                        className="input"
                      />
                      <input
                        type="number"
                        step="0.01"
                        placeholder="Tick Size"
                        value={newInstrument.tick_size}
                        onChange={(e) => setNewInstrument(prev => ({ ...prev, tick_size: parseFloat(e.target.value) || 0.05 }))}
                        className="input"
                      />
                    </div>
                    <div className="flex gap-2 mt-3">
                      <button
                        onClick={() => handleAddInstrument(exchange.code)}
                        className="btn btn-primary btn-sm flex items-center gap-1"
                      >
                        <Plus size={14} />
                        Add
                      </button>
                      <button
                        onClick={() => setShowAddForm(null)}
                        className="btn btn-secondary btn-sm"
                      >
                        Cancel
                      </button>
                    </div>
                  </div>
                )}

                <table className="table w-full">
                  <thead>
                    <tr>
                      <th className="text-left p-3">Instrument</th>
                      <th className="text-right p-3">Lot Size</th>
                      <th className="text-right p-3">Tick Size</th>
                      <th className="text-right p-3">ATM Interval</th>
                      <th className="text-center p-3">Index Spot</th>
                      <th className="text-center p-3">Status</th>
                      <th className="text-right p-3">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {exchange.instruments.map(inst => (
                      <tr key={inst.id} className="border-t border-dark-border hover:bg-dark-hover">
                        <td className="p-3">
                          <div className="font-medium">{inst.id}</div>
                          <div className="text-sm text-dark-muted">{inst.name}</div>
                        </td>
                        <td className="p-3 text-right font-mono">
                          {editingInstrument === `${exchange.code}-${inst.id}` ? (
                            <input
                              type="number"
                              defaultValue={inst.lot_size}
                              className="input w-20 text-right"
                              id={`lot-${exchange.code}-${inst.id}`}
                            />
                          ) : (
                            inst.lot_size
                          )}
                        </td>
                        <td className="p-3 text-right font-mono">
                          {editingInstrument === `${exchange.code}-${inst.id}` ? (
                            <input
                              type="number"
                              step="0.01"
                              defaultValue={inst.tick_size}
                              className="input w-20 text-right"
                              id={`tick-${exchange.code}-${inst.id}`}
                            />
                          ) : (
                            inst.tick_size
                          )}
                        </td>
                        <td className="p-3 text-right font-mono">
                          {editingInstrument === `${exchange.code}-${inst.id}` ? (
                            <input
                              type="number"
                              defaultValue={inst.atm_interval}
                              className="input w-20 text-right"
                              id={`atm-${exchange.code}-${inst.id}`}
                            />
                          ) : (
                            inst.atm_interval
                          )}
                        </td>
                        <td className="p-3 text-center">
                          {inst.use_index_spot ? (
                            <span className="text-profit">Yes</span>
                          ) : (
                            <span className="text-dark-muted">No</span>
                          )}
                        </td>
                        <td className="p-3 text-center">
                          <button
                            onClick={() => handleToggleInstrument(exchange.code, inst.id)}
                            className={`flex items-center justify-center mx-auto ${
                              inst.enabled ? 'text-profit' : 'text-dark-muted'
                            }`}
                            title={inst.enabled ? 'Click to disable' : 'Click to enable'}
                          >
                            {inst.enabled ? (
                              <ToggleRight size={28} />
                            ) : (
                              <ToggleLeft size={28} />
                            )}
                          </button>
                        </td>
                        <td className="p-3 text-right">
                          <div className="flex items-center justify-end gap-1">
                            {editingInstrument === `${exchange.code}-${inst.id}` ? (
                              <>
                                <button
                                  onClick={() => {
                                    const lotEl = document.getElementById(`lot-${exchange.code}-${inst.id}`)
                                    const tickEl = document.getElementById(`tick-${exchange.code}-${inst.id}`)
                                    const atmEl = document.getElementById(`atm-${exchange.code}-${inst.id}`)
                                    handleUpdateInstrument(exchange.code, inst.id, {
                                      lot_size: parseInt(lotEl?.value) || inst.lot_size,
                                      tick_size: parseFloat(tickEl?.value) || inst.tick_size,
                                      atm_interval: parseInt(atmEl?.value) || inst.atm_interval
                                    })
                                  }}
                                  className="btn btn-primary btn-sm"
                                  title="Save"
                                >
                                  <Save size={14} />
                                </button>
                                <button
                                  onClick={() => setEditingInstrument(null)}
                                  className="btn btn-secondary btn-sm"
                                >
                                  Cancel
                                </button>
                              </>
                            ) : (
                              <>
                                <button
                                  onClick={() => setEditingInstrument(`${exchange.code}-${inst.id}`)}
                                  className="btn btn-secondary btn-sm"
                                  title="Edit"
                                >
                                  Edit
                                </button>
                                <button
                                  onClick={() => handleDeleteInstrument(exchange.code, inst.id)}
                                  className="btn btn-danger btn-sm"
                                  title="Delete"
                                >
                                  <Trash2 size={14} />
                                </button>
                              </>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                    {exchange.instruments.length === 0 && (
                      <tr>
                        <td colSpan={7} className="p-6 text-center text-dark-muted">
                          No instruments configured. Click &quot;Add Instrument&quot; to create one.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        ))}
      </div>

      {/* Help Text */}
      <div className="mt-6 p-4 bg-dark-hover rounded-lg text-sm text-dark-muted">
        <h3 className="font-medium text-dark-text mb-2">Configuration Guide</h3>
        <ul className="list-disc list-inside space-y-1">
          <li><strong>Lot Size:</strong> Number of units per lot (e.g., NIFTY = 25, BANKNIFTY = 15)</li>
          <li><strong>Tick Size:</strong> Minimum price movement (e.g., 0.05 for indices, 1 for commodities)</li>
          <li><strong>ATM Interval:</strong> Strike price gap (e.g., 50 for NIFTY, 100 for BANKNIFTY)</li>
          <li><strong>Index Spot:</strong> Whether to use spot index price instead of futures</li>
          <li><strong>Status:</strong> Enable/disable instruments for trading. Disabled instruments won&apos;t appear in Welcome screen.</li>
        </ul>
      </div>
    </div>
  )
}

export default InstrumentConfig
