import { useEffect, useState } from 'react'
import { Plus, Edit2, Trash2, X } from 'lucide-react'
import { customerApi, supplierApi } from '@/services/api'
import type { Customer, Supplier } from '@/types'
import ContactForm, { type ContactFormProps } from '@/components/forms/ContactForm'
import { useCompany } from '@/contexts/CompanyContext'
import { useSortableTable } from '@/hooks/useSortableTable'
import SortableHeader from '@/components/SortableHeader'
import { useToast } from '@/contexts/ToastContext'
import { useAIForm } from '@/contexts/AIFormContext'

export default function Customers() {
  const { selectedCompany } = useCompany()
  const { showToast } = useToast()
  const { pendingForm, clearForm } = useAIForm()
  const [customers, setCustomers] = useState<Customer[]>([])
  const [suppliers, setSuppliers] = useState<Supplier[]>([])
  const [loading, setLoading] = useState(true)
  const [showCreateCustomerModal, setShowCreateCustomerModal] = useState(false)
  const [showCreateSupplierModal, setShowCreateSupplierModal] = useState(false)
  const [editingCustomer, setEditingCustomer] = useState<Customer | null>(null)
  const [editingSupplier, setEditingSupplier] = useState<Supplier | null>(null)
  const [activeTab, setActiveTab] = useState<'customers' | 'suppliers'>('customers')
  const [customerInitialData, setCustomerInitialData] = useState<Partial<Customer> | undefined>()
  const [supplierInitialData, setSupplierInitialData] = useState<Partial<Supplier> | undefined>()

  useEffect(() => {
    if (!pendingForm) return
    if (pendingForm.type === 'customer') {
      const d = pendingForm.data
      setCustomerInitialData({
        name: (d.name as string) || '',
        org_number: (d.org_number as string) || '',
        email: (d.email as string) || '',
        phone: (d.phone as string) || '',
        address: (d.address as string) || '',
        postal_code: (d.postal_code as string) || '',
        city: (d.city as string) || '',
      })
      setActiveTab('customers')
      setShowCreateCustomerModal(true)
      clearForm()
    } else if (pendingForm.type === 'supplier') {
      const d = pendingForm.data
      setSupplierInitialData({
        name: (d.name as string) || '',
        org_number: (d.org_number as string) || '',
        email: (d.email as string) || '',
        phone: (d.phone as string) || '',
        address: (d.address as string) || '',
        postal_code: (d.postal_code as string) || '',
        city: (d.city as string) || '',
      })
      setActiveTab('suppliers')
      setShowCreateSupplierModal(true)
      clearForm()
    }
  }, [pendingForm, clearForm])

  // Sorting for customers
  const { sortedData: sortedCustomers, sortConfig: customerSortConfig, requestSort: requestCustomerSort } = useSortableTable(
    customers,
    { key: 'name', direction: 'asc' }
  )

  // Sorting for suppliers
  const { sortedData: sortedSuppliers, sortConfig: supplierSortConfig, requestSort: requestSupplierSort } = useSortableTable(
    suppliers,
    { key: 'name', direction: 'asc' }
  )

  useEffect(() => {
    loadData()
  }, [selectedCompany])

  const loadData = async () => {
    if (!selectedCompany) {
      setLoading(false)
      return
    }

    try {
      setLoading(true)
      const [customersRes, suppliersRes] = await Promise.all([
        customerApi.list(selectedCompany.id, false), // Load all customers (not just active)
        supplierApi.list(selectedCompany.id, false), // Load all suppliers
      ])
      setCustomers(customersRes.data)
      setSuppliers(suppliersRes.data)
    } catch (error) {
      console.error('Failed to load data:', error)
    } finally {
      setLoading(false)
    }
  }

  const deleteCustomer = async (id: number) => {
    if (!confirm('Är du säker på att du vill ta bort denna kund?')) return

    try {
      await customerApi.delete(id)
      await loadData()
    } catch (error) {
      console.error('Failed to delete customer:', error)
      showToast('Kunde inte ta bort kunden', 'error')
    }
  }

  const deleteSupplier = async (id: number) => {
    if (!confirm('Är du säker på att du vill ta bort denna leverantör?')) return

    try {
      await supplierApi.delete(id)
      await loadData()
    } catch (error) {
      console.error('Failed to delete supplier:', error)
      showToast('Kunde inte ta bort leverantören', 'error')
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64">
        <p className="text-gray-500">Laddar...</p>
      </div>
    )
  }

  return (
    <div>
      <h1 className="text-3xl font-bold mb-6">Kunder & Leverantörer</h1>

      {/* Tabs */}
      <div className="border-b border-gray-200 mb-6">
        <nav className="-mb-px flex space-x-8">
          <button
            onClick={() => setActiveTab('customers')}
            className={`py-4 px-1 border-b-2 font-medium text-sm ${
              activeTab === 'customers'
                ? 'border-primary-500 text-primary-600'
                : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300'
            }`}
          >
            Kunder ({customers.length})
          </button>
          <button
            onClick={() => setActiveTab('suppliers')}
            className={`py-4 px-1 border-b-2 font-medium text-sm ${
              activeTab === 'suppliers'
                ? 'border-primary-500 text-primary-600'
                : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300'
            }`}
          >
            Leverantörer ({suppliers.length})
          </button>
        </nav>
      </div>

      {/* Customers Tab */}
      {activeTab === 'customers' && (
        <div>
          <div className="flex justify-between items-center mb-4">
            <h2 className="text-2xl font-bold">Kunder</h2>
            <button
              onClick={() => setShowCreateCustomerModal(true)}
              className="btn btn-primary inline-flex items-center"
            >
              <Plus className="w-4 h-4 mr-2" />
              Ny kund
            </button>
          </div>

          {customers.length === 0 ? (
            <div className="card">
              <p className="text-gray-600">Inga kunder ännu. Skapa din första kund!</p>
            </div>
          ) : (
            <div className="card overflow-x-auto">
              <table className="min-w-full divide-y divide-gray-200">
                <thead className="bg-gray-50">
                  <tr>
                    <SortableHeader label="Namn" sortKey="name" sortConfig={customerSortConfig} onSort={requestCustomerSort} />
                    <SortableHeader label="Org.nr" sortKey="org_number" sortConfig={customerSortConfig} onSort={requestCustomerSort} />
                    <SortableHeader label="Kontaktperson" sortKey="contact_person" sortConfig={customerSortConfig} onSort={requestCustomerSort} />
                    <SortableHeader label="E-post" sortKey="email" sortConfig={customerSortConfig} onSort={requestCustomerSort} />
                    <SortableHeader label="Stad" sortKey="city" sortConfig={customerSortConfig} onSort={requestCustomerSort} />
                    <SortableHeader label="Betalvillkor" sortKey="payment_terms_days" sortConfig={customerSortConfig} onSort={requestCustomerSort} align="center" />
                    <th className="px-4 py-3 text-center text-xs font-medium text-gray-500 uppercase">
                      Status
                    </th>
                    <th className="px-4 py-3 text-center text-xs font-medium text-gray-500 uppercase">
                      Åtgärder
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-200 bg-white">
                  {sortedCustomers.map((customer) => (
                    <tr key={customer.id} className="hover:bg-gray-50">
                      <td className="px-4 py-3 text-sm font-medium">{customer.name}</td>
                      <td className="px-4 py-3 text-sm">{customer.org_number || '-'}</td>
                      <td className="px-4 py-3 text-sm">{customer.contact_person || '-'}</td>
                      <td className="px-4 py-3 text-sm">{customer.email || '-'}</td>
                      <td className="px-4 py-3 text-sm">{customer.city || '-'}</td>
                      <td className="px-4 py-3 text-sm text-center">{customer.payment_terms_days} dagar</td>
                      <td className="px-4 py-3 text-center">
                        <span className={`px-2 py-1 text-xs rounded ${customer.active ? 'bg-green-200 text-green-800' : 'bg-gray-200 text-gray-800'}`}>
                          {customer.active ? 'Aktiv' : 'Inaktiv'}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-center">
                        <div className="flex items-center justify-center gap-2">
                          <button
                            onClick={() => setEditingCustomer(customer)}
                            className="text-primary-600 hover:text-primary-800 p-1"
                            title="Redigera"
                          >
                            <Edit2 className="w-4 h-4" />
                          </button>
                          <button
                            onClick={() => deleteCustomer(customer.id)}
                            className="text-red-600 hover:text-red-800 p-1"
                            title="Ta bort"
                          >
                            <Trash2 className="w-4 h-4" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* Suppliers Tab */}
      {activeTab === 'suppliers' && (
        <div>
          <div className="flex justify-between items-center mb-4">
            <h2 className="text-2xl font-bold">Leverantörer</h2>
            <button
              onClick={() => setShowCreateSupplierModal(true)}
              className="btn btn-primary inline-flex items-center"
            >
              <Plus className="w-4 h-4 mr-2" />
              Ny leverantör
            </button>
          </div>

          {suppliers.length === 0 ? (
            <div className="card">
              <p className="text-gray-600">Inga leverantörer ännu. Skapa din första leverantör!</p>
            </div>
          ) : (
            <div className="card overflow-x-auto">
              <table className="min-w-full divide-y divide-gray-200">
                <thead className="bg-gray-50">
                  <tr>
                    <SortableHeader label="Namn" sortKey="name" sortConfig={supplierSortConfig} onSort={requestSupplierSort} />
                    <SortableHeader label="Org.nr" sortKey="org_number" sortConfig={supplierSortConfig} onSort={requestSupplierSort} />
                    <SortableHeader label="Kontaktperson" sortKey="contact_person" sortConfig={supplierSortConfig} onSort={requestSupplierSort} />
                    <SortableHeader label="E-post" sortKey="email" sortConfig={supplierSortConfig} onSort={requestSupplierSort} />
                    <SortableHeader label="Stad" sortKey="city" sortConfig={supplierSortConfig} onSort={requestSupplierSort} />
                    <SortableHeader label="Betalvillkor" sortKey="payment_terms_days" sortConfig={supplierSortConfig} onSort={requestSupplierSort} align="center" />
                    <th className="px-4 py-3 text-center text-xs font-medium text-gray-500 uppercase">
                      Status
                    </th>
                    <th className="px-4 py-3 text-center text-xs font-medium text-gray-500 uppercase">
                      Åtgärder
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-200 bg-white">
                  {sortedSuppliers.map((supplier) => (
                    <tr key={supplier.id} className="hover:bg-gray-50">
                      <td className="px-4 py-3 text-sm font-medium">{supplier.name}</td>
                      <td className="px-4 py-3 text-sm">{supplier.org_number || '-'}</td>
                      <td className="px-4 py-3 text-sm">{supplier.contact_person || '-'}</td>
                      <td className="px-4 py-3 text-sm">{supplier.email || '-'}</td>
                      <td className="px-4 py-3 text-sm">{supplier.city || '-'}</td>
                      <td className="px-4 py-3 text-sm text-center">{supplier.payment_terms_days} dagar</td>
                      <td className="px-4 py-3 text-center">
                        <span className={`px-2 py-1 text-xs rounded ${supplier.active ? 'bg-green-200 text-green-800' : 'bg-gray-200 text-gray-800'}`}>
                          {supplier.active ? 'Aktiv' : 'Inaktiv'}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-center">
                        <div className="flex items-center justify-center gap-2">
                          <button
                            onClick={() => setEditingSupplier(supplier)}
                            className="text-primary-600 hover:text-primary-800 p-1"
                            title="Redigera"
                          >
                            <Edit2 className="w-4 h-4" />
                          </button>
                          <button
                            onClick={() => deleteSupplier(supplier.id)}
                            className="text-red-600 hover:text-red-800 p-1"
                            title="Ta bort"
                          >
                            <Trash2 className="w-4 h-4" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* Create/Edit Customer Modal */}
      {(showCreateCustomerModal || editingCustomer) && selectedCompany && (
        <ContactModal
          kind="customer"
          companyId={selectedCompany.id}
          contact={editingCustomer}
          initialData={customerInitialData}
          onClose={() => {
            setShowCreateCustomerModal(false)
            setEditingCustomer(null)
            setCustomerInitialData(undefined)
          }}
          onSuccess={() => {
            setShowCreateCustomerModal(false)
            setEditingCustomer(null)
            setCustomerInitialData(undefined)
            loadData()
          }}
        />
      )}

      {/* Create/Edit Supplier Modal */}
      {(showCreateSupplierModal || editingSupplier) && selectedCompany && (
        <ContactModal
          kind="supplier"
          companyId={selectedCompany.id}
          contact={editingSupplier}
          initialData={supplierInitialData}
          onClose={() => {
            setShowCreateSupplierModal(false)
            setEditingSupplier(null)
            setSupplierInitialData(undefined)
          }}
          onSuccess={() => {
            setShowCreateSupplierModal(false)
            setEditingSupplier(null)
            setSupplierInitialData(undefined)
            loadData()
          }}
        />
      )}
    </div>
  )
}

interface ContactModalProps extends Omit<ContactFormProps, 'onCancel'> {
  onClose: () => void
}

function ContactModal({ onClose, ...form }: ContactModalProps) {
  const swedish = form.kind === 'supplier' ? 'leverantör' : 'kund'
  return (
    <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center p-4 z-50">
      <div className="bg-white rounded-lg max-w-2xl w-full max-h-[90vh] overflow-y-auto">
        <div className="sticky top-0 bg-white border-b px-6 py-4 flex justify-between items-center">
          <h2 className="text-2xl font-bold">{form.contact ? `Redigera ${swedish}` : `Ny ${swedish}`}</h2>
          <button onClick={onClose} className="text-gray-500 hover:text-gray-700">
            <X className="w-6 h-6" />
          </button>
        </div>
        <div className="p-6">
          <ContactForm {...form} onCancel={onClose} />
        </div>
      </div>
    </div>
  )
}
